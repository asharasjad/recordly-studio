"""Claude: the research step (an agent loop with tools) and the scripting step (structured output)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

import anthropic
from anthropic import beta_tool
from pydantic import ValidationError

from . import sources
from .config import Config
from .models import Story, StoryList, VideoScript
from .rules import check

PLAYBOOK = Path(__file__).resolve().parent.parent / "playbook"
FALLBACK_BETA = "server-side-fallback-2026-07-01"

Log = Callable[[str], None]


class ClaudeAgent:
    def __init__(self, cfg: Config, client: anthropic.Anthropic | None = None):
        self.cfg = cfg
        self.client = client or anthropic.Anthropic(max_retries=4)
        self.research_system = (PLAYBOOK / "research.md").read_text()
        self.script_system = (PLAYBOOK / "scripts.md").read_text()
        self.usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0,
                      "cache_creation_input_tokens": 0, "web_search_requests": 0}

    def _count(self, usage) -> None:
        if not usage:
            return
        for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
            self.usage[k] += getattr(usage, k, 0) or 0
        stu = getattr(usage, "server_tool_use", None)
        if stu:
            self.usage["web_search_requests"] += getattr(stu, "web_search_requests", 0) or 0

    # ---------------- Research ----------------

    def research(self, date: str, split: dict[str, int], focus: str, history: list[str], log: Log) -> StoryList:
        submitted: dict[str, StoryList] = {}

        @beta_tool
        def submit_stories(stories_json: str) -> str:
            """Submit the final story list. Call once, when research is complete.

            Args:
                stories_json: A JSON object {"stories": [...], "skipped": [...]}. Each story has category
                    (top|hack|repo|model|workstation), title, hook, summary, traction, caveats, flags
                    (any of THIN, UNVERIFIED, UNCONFIRMED, RESURFACING), follow_up_of, sources
                    ([{label, url}], 2-5 items) and repo_or_model_url.
            """
            try:
                parsed = StoryList.model_validate(json.loads(stories_json))
            except (json.JSONDecodeError, ValidationError) as e:
                return f"Error: the JSON is invalid ({str(e)[:800]}). Fix it and call submit_stories again."
            bad = [s.title for s in parsed.stories if len(s.sources) < 2]
            if bad:
                return f"Error: these stories need at least two sources: {bad}. Add sources and resubmit."
            submitted["result"] = parsed
            return f"Received {len(parsed.stories)} stories. You are done; reply with a one-line summary."

        enabled = sources.enabled(self.cfg)
        tools = [
            {"type": "web_search_20260209", "name": "web_search", "max_uses": self.cfg.web_search_max_uses},
            {"type": "web_fetch_20260209", "name": "web_fetch", "max_uses": self.cfg.web_search_max_uses},
            *sources.tools(self.cfg),
            submit_stories,
        ]
        split_text = ", ".join(f"{n} {k}" for k, n in split.items() if n)
        avail = ", ".join(k for k, v in enabled.items() if v) + ", web search and fetch"
        missing = [k for k, v in enabled.items() if not v]
        user = (
            f"Today is {date} (Europe/London).\n"
            f"Split: {split_text} ({sum(split.values())} stories).\n"
            f"Focus: {focus or 'none'}.\n"
            f"Sources you can use: {avail}."
            + (f" Not available today: {', '.join(missing)} (do not pretend to have checked them)." if missing else "")
            + "\n\nRecently covered (do not repeat unless there is real news):\n"
            + ("\n".join(f"- {h}" for h in history[-150:]) or "- nothing yet")
        )
        log(f"Researching with {self.cfg.model}; sources: {avail}")
        runner = self.client.beta.messages.tool_runner(
            model=self.cfg.model,
            max_tokens=16000,
            max_iterations=self.cfg.research_max_iterations,
            system=[{"type": "text", "text": self.research_system, "cache_control": {"type": "ephemeral"}}],
            thinking={"type": "adaptive"},
            output_config={"effort": self.cfg.effort},
            betas=[FALLBACK_BETA],
            fallbacks="default",
            tools=tools,
            messages=[{"role": "user", "content": user}],
        )
        last = None
        for message in runner:
            last = message
            self._count(getattr(message, "usage", None))
            for block in message.content:
                if block.type == "server_tool_use" and block.name == "web_search":
                    log(f"Searching the web: {str(block.input.get('query', ''))[:80]}")
                elif block.type == "server_tool_use" and block.name == "web_fetch":
                    log(f"Reading {str(block.input.get('url', ''))[:90]}")
                elif block.type == "tool_use" and block.name != "submit_stories":
                    log(f"{block.name}: {json.dumps(block.input)[:90]}")
            if "result" in submitted:
                break
        if "result" not in submitted:
            reason = getattr(last, "stop_reason", None)
            raise RuntimeError(f"Research ended without a story list (stop reason: {reason}).")
        return submitted["result"]

    # ---------------- Scripting ----------------

    def write_script(self, story: Story, log: Log, max_attempts: int = 3) -> tuple[VideoScript, list[str]]:
        """Returns the script and any rule problems left after the retries (empty when it passes)."""
        brief = json.dumps(story.model_dump(), ensure_ascii=False, indent=1)
        messages: list = [{"role": "user", "content": f"Write the script for this story.\n\n{brief}"}]
        script: VideoScript | None = None
        problems: list[str] = []
        for attempt in range(1, max_attempts + 1):
            response = self.client.messages.parse(
                model=self.cfg.model,
                max_tokens=16000,
                system=[{"type": "text", "text": self.script_system, "cache_control": {"type": "ephemeral"}}],
                thinking={"type": "adaptive"},
                output_config={"effort": "medium"},
                messages=messages,
                output_format=VideoScript,
            )
            self._count(response.usage)
            if response.stop_reason == "refusal":
                raise RuntimeError(f"Claude declined to script '{story.title}'.")
            script = response.parsed_output
            if script is None:
                raise RuntimeError(f"No script returned for '{story.title}' (stop reason {response.stop_reason}).")
            report = check([b.model_dump() for b in script.beats], script.link, script.cta)
            problems = report.problems
            if not problems:
                return script, []
            log(f"Script '{story.title[:40]}' attempt {attempt}: {'; '.join(problems)}")
            messages.append({"role": "assistant", "content": response.content})
            messages.append({"role": "user", "content":
                             "The script breaks these rules: " + "; ".join(problems) +
                             f". It has {report.words} spoken words. Rewrite it so every rule passes."})
        return script, problems  # best effort; the phone shows the remaining problems
