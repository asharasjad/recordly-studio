# Recordly Studio

The backend for the Recordly iPhone app. Each day it uses Claude to research trending stories, writes the four-beat scripts (checked against the house rules in code), screenshots every source, and serves the finished Day Pack to the phone.

## Flow
1. **Start a run.** Do it from the phone (Studio tab) or let it start on the schedule.
2. **Research (Claude):** web search and fetch, plus GitHub, Hugging Face and X (X only once `X_BEARER_TOKEN` is set).
3. **Story review on the phone:** keep or drop each story.
4. **Scripts (Claude):** each script goes through the rule check, with up to 3 rewrites.
5. **Screenshots:** headless Chromium captures one 1320x2868 image per beat, in order.
6. **Final review on the phone:** approve the pack, and it appears in the Record tab.

## Environment (set in Coolify, never committed)
| Name | Needed | What |
|---|---|---|
| `ANTHROPIC_API_KEY` | yes | Claude API key from console.anthropic.com (billed per use) |
| `RECORDLY_TOKEN` | yes | A long random string. Paste the same value into the app's Settings |
| `X_BEARER_TOKEN` | no | Official X API token; turns on X search |
| `GITHUB_TOKEN` | no | Raises GitHub API limits |
| `RECORDLY_MODEL` | no | Default `claude-opus-5-5` |
| `RECORDLY_EFFORT` | no | Default `high` (research) |
| `RECORDLY_SCHEDULE` | no | First-boot run times such as `07:30`. Change them later from the app |
| `RECORDLY_MAX_RUNS_PER_DAY` | no | Spending guard, default 2 |

Times use Europe/London. The schedule lives in `/data/settings.json` and changes through `PUT /api/settings`, with no redeploy.

## Storage
Everything lives on the `recordly-data` volume at `/data`: runs, history (so stories don't repeat), settings, and `packs/<date>/` with pack.json, images, news.md, scripts.md, list.md and captions.txt.

## Security
- **Network:** the service listens only on `127.0.0.1:18807` and is reached over Tailscale. Every API route except health needs the Bearer token.
- **Container:** read-only root, all capabilities dropped, no-new-privileges, non-root user, and memory, CPU and PID limits.
- **Untrusted content:** fetched web and repo content is treated as data. The prompts tell Claude to ignore any instructions found in it.

## Develop
```bash
pip install -r requirements.txt pytest && playwright install chromium
pytest -q
```
