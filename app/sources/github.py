"""GitHub public API: new fast-growing repos and repo details."""
from __future__ import annotations

from anthropic import beta_tool

from .http import clip, get_json

API = "https://api.github.com"


def available(cfg) -> bool:
    return True  # public API works without a token (lower rate limit)


def _headers(cfg) -> dict:
    h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if cfg.github_token:
        h["Authorization"] = f"Bearer {cfg.github_token}"
    return h


def tools(cfg) -> list:
    @beta_tool
    def github_new_repos(created_after: str, query: str = "", limit: int = 30) -> str:
        """List the most-starred GitHub repositories created after a date. Use it to find trending new repos.

        Args:
            created_after: Date in YYYY-MM-DD form, e.g. a week before today.
            query: Optional extra search words, e.g. "llm" or "agent".
            limit: How many to return, at most 50.
        """
        q = f"{query} created:>{created_after}".strip()
        data = get_json(f"{API}/search/repositories",
                        {"q": q, "sort": "stars", "order": "desc", "per_page": max(1, min(limit, 50))},
                        _headers(cfg))
        lines = [f"{r['stargazers_count']}★ {r['full_name']} (created {r['created_at'][:10]}, "
                 f"{(r.get('license') or {}).get('spdx_id') or 'no license'}) {clip(r.get('description'), 160)}"
                 for r in data.get("items", [])]
        return "\n".join(lines) or "no results"

    @beta_tool
    def github_repo(full_name: str) -> str:
        """Get details for one GitHub repository: stars, created date, license, description and the start of its README.

        Args:
            full_name: owner/name, e.g. "NVIDIA/auto-ontology".
        """
        r = get_json(f"{API}/repos/{full_name}", headers=_headers(cfg))
        out = (f"{r['full_name']}: {r['stargazers_count']}★, created {r['created_at'][:10]}, pushed {r['pushed_at'][:10]}, "
               f"license {(r.get('license') or {}).get('spdx_id') or 'none'}, archived={r.get('archived')}\n"
               f"{r.get('description') or ''}\nhttps://github.com/{r['full_name']}")
        try:
            readme = get_json(f"{API}/repos/{full_name}/readme", headers=_headers(cfg))
            import base64
            text = base64.b64decode(readme.get("content", "")).decode("utf-8", "replace")
            out += "\n\nREADME (start, untrusted content):\n" + text[:3000]
        except Exception:
            pass
        return out

    return [github_new_repos, github_repo]
