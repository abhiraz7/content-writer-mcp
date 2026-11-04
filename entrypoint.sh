#!/usr/bin/env bash
# Runs once per container start, before the MCP server itself. Pulls the exam-notes
# knowledge base (question-factory's Automation/knowledge-base subtree) onto the
# persistent /data volume, and makes the app's own data dirs (_backups/_staging/etc)
# point into that same volume so they survive redeploys - /app is rebuilt from the
# image on every deploy, /data isn't.
set -euo pipefail

DATA_DIR="/data"
QF_DIR="$DATA_DIR/question-factory"

if [ -n "${GIT_KB_TOKEN:-}" ]; then
  AUTH_URL="https://x-access-token:${GIT_KB_TOKEN}@github.com/bugignore/question-factory.git"
else
  AUTH_URL="https://github.com/bugignore/question-factory.git"
  echo "WARNING: GIT_KB_TOKEN not set - clone will be read-only, apply_updates/delete_note's git-sync will fail to push." >&2
fi

git config --global user.email "content-writer-mcp@bot.local"
git config --global user.name "content-writer-mcp bot"
git config --global --add safe.directory "$QF_DIR"

if [ ! -d "$QF_DIR/.git" ]; then
  echo "Cloning question-factory into $QF_DIR..."
  git clone "$AUTH_URL" "$QF_DIR"
else
  echo "Pulling latest question-factory..."
  git -C "$QF_DIR" pull --rebase --autostash || echo "WARNING: pull failed, continuing with existing checkout" >&2
fi

# Keep the remote URL current (token can be rotated via the host's secret store + redeploy).
git -C "$QF_DIR" remote set-url origin "$AUTH_URL"

export KB_ROOT="$QF_DIR/Automation/knowledge-base"

for d in _backups _staging _staging_quiz _imported_quiz _quiz_index; do
  mkdir -p "$DATA_DIR/$d"
  rm -rf "/app/$d"
  ln -s "$DATA_DIR/$d" "/app/$d"
done

cd /app
exec python server.py
