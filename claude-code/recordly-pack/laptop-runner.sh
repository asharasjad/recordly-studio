#!/bin/sh
# Runs the Recordly runner on this Mac, so Find news jobs you send to "Laptop" in the app are researched
# and written here, with live X search through your logged-in Agent Reach browser.
#
#   laptop-runner.sh start    install and start it (it also starts again when you log in)
#   laptop-runner.sh stop     stop it and stop starting it at login
#   laptop-runner.sh status   is it running? is Studio reachable?
#   laptop-runner.sh log      follow what it is doing
#
# Needs: Tailscale on, the token file at ~/.config/recordly/token (the same RECORDLY_TOKEN as in Coolify,
# created by you; this script never reads or prints it), Claude Code, and Agent Reach logged in to X.
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
LABEL=app.recordly.laptop-runner
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
WORK="$HOME/recordly-work"
LOG="$WORK/runner.log"
URL_FILE="$HOME/.config/recordly/url"
URL=$( [ -f "$URL_FILE" ] && tr -d ' \n' < "$URL_FILE" || echo "https://vmi3790942.taildde6c7.ts.net:8464" )
TOKEN_FILE="$HOME/.config/recordly/token"
PY=$(command -v python3)

check() {
  ok=1
  if [ -s "$TOKEN_FILE" ]; then echo "token file: present"; else echo "token file: MISSING at $TOKEN_FILE"; ok=0; fi
  if curl -fsS -m 8 "$URL/api/health" >/dev/null 2>&1; then echo "Studio: reachable at $URL"; else echo "Studio: NOT reachable at $URL (is Tailscale on?)"; ok=0; fi
  if [ -x "$HOME/.local/bin/claude" ] || command -v claude >/dev/null; then echo "Claude Code: found"; else echo "Claude Code: MISSING"; ok=0; fi
  if [ -x "$HOME/.local/bin/agent-reach" ] || command -v agent-reach >/dev/null; then echo "Agent Reach: found"; else echo "Agent Reach: MISSING (X search falls back to the public feed)"; fi
  [ "$ok" = 1 ]
}

case "${1:-status}" in
  start)
    check || { echo "Fix the items above, then run: $0 start"; exit 1; }
    mkdir -p "$WORK" "$HOME/.claude/skills" "$HOME/Library/LaunchAgents"
    # Claude Code finds /recordly-pack here; point it at this checkout so edits apply at once.
    SKILL="$HOME/.claude/skills/recordly-pack"
    if [ -e "$SKILL" ] && [ ! -L "$SKILL" ]; then echo "$SKILL exists and is not a link; move it away first."; exit 1; fi
    ln -sfn "$HERE" "$SKILL"
    cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>$PY</string><string>$SKILL/runner.py</string></array>
  <key>EnvironmentVariables</key><dict>
    <key>RECORDLY_RUNNER</key><string>laptop</string>
    <key>RECORDLY_URL</key><string>$URL</string>
    <key>RECORDLY_WORK</key><string>$WORK</string>
    <key>SSL_CERT_FILE</key><string>/etc/ssl/cert.pem</string>
    <key>PATH</key><string>$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$(dirname "$PY"):/usr/bin:/bin</string>
  </dict>
  <key>WorkingDirectory</key><string>$WORK</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict></plist>
EOF
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    sleep 2
    tail -n 3 "$LOG"
    echo "Laptop runner is on. In the Recordly app, choose Run on: Laptop, then Find news."
    ;;
  stop)
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"
    echo "Laptop runner stopped."
    ;;
  status)
    check || true
    if launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then echo "runner: running"; else echo "runner: not running"; fi
    [ -f "$LOG" ] && tail -n 5 "$LOG" || true
    ;;
  log)
    tail -f "$LOG"
    ;;
  *)
    echo "Usage: $0 start|stop|status|log"; exit 2
    ;;
esac
