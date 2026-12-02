#!/bin/sh
# Starts the Recordly runner in a tmux session called "recordly" unless it is already running.
# Safe to call often: cron runs it every 5 minutes and at boot, so the runner comes back on its own.
tmux has-session -t recordly 2>/dev/null && exit 0
mkdir -p "$HOME/recordly-work"
tmux new-session -d -s recordly \
  "python3 $HOME/.claude/skills/recordly-pack/runner.py >> $HOME/recordly-work/runner.log 2>&1"
