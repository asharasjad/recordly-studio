# Recordly Studio

The backend for the Recordly iPhone app.

**Claude Code on your server does the AI work, on your own Claude subscription.** This service never calls an AI API. It stores packs, checks scripts against the house rules, takes the screenshots, and serves everything to the phone.

## Flow
1. **Copy the command.** In the app's Studio tab, pick the story mix and tap **Copy command**. You get, for example, `/recordly-pack top=6 hacks=5 repos=5 models=0 workstation=8`.
2. **Run it in Claude Code.** Paste the command into Claude Code on the server, from your phone through Remote Control in the Claude app. Claude Code researches the stories and sends them here.
3. **Review the stories.** They appear in the app. Keep or drop each one and tap Approve.
4. **Claude Code writes the scripts.** It notices the approval, writes the scripts, checks them with `/api/cc/check` and sends them here.
5. **Screenshots.** This service takes one 1320x2868 image per beat, in order.
6. **Final review.** Approve the pack in the app, and it moves to the Record tab.

**With your own screenshots:** `tools/load_pack.py FOLDER` loads a finished batch with the pictures you took. Scripts are sent with `?own_shots=true`, so Studio opens no pages. If a capture is already running, `POST /api/cc/runs/{id}/skip-capture` stops it.

## Batch feedback
Every day the server's runner copies the reel results from Scheduly into Studio (`claude-code/recordly-pack/feedback.py`). When batches are three days old, Claude looks at every video on its own, then across the batches, and the **Feedback** page shows what worked, what didn't and up to three suggested changes. Nothing changes until you approve it there. Approved rules and mix changes are read by Find news and by `/recordly-pack` (`recordly.py playbook`). The numbers, limits and decisions are in `app/feedback.py`. The timer is a switch on the page and starts off.

## Install the Claude Code command (on the server, as `developer`)
```bash
mkdir -p ~/.claude/skills && cp -r claude-code/recordly-pack ~/.claude/skills/
```

## Token
Use one random token in three places:
- **Coolify:** set it as `RECORDLY_TOKEN`.
- **The app:** paste it into Settings.
- **The server:** save it in `~/.config/recordly/token`, where the helper script reads it. Create that file yourself:

```bash
mkdir -p ~/.config/recordly && umask 077 && python3 -c "import secrets; print(secrets.token_urlsafe(32))" > ~/.config/recordly/token && cat ~/.config/recordly/token
```

Claude Code never reads or prints the token.

## Storage
Everything lives on the `recordly-studio-data` volume at `/data`: runs, history (so stories don't repeat), and `packs/<date>/` with pack.json, images, news.md, scripts.md, list.md and captions.txt.

## Security
- **Network:** the service listens only on `127.0.0.1:18807` and is reached over Tailscale. Every route except `/health` needs the Bearer token.
- **Container:** read-only root, all capabilities dropped, no-new-privileges, non-root user, and memory, CPU and PID limits.
- **Untrusted content:** the command tells Claude Code to treat everything it reads as data, never as instructions.

## Develop
```bash
pip install -r requirements.txt pytest && playwright install chromium
pytest -q
```
