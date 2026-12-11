#!/usr/bin/env bash
# Fetches question-factory (topic bank, prompts, published notes) and starts the server.
# The checkout is read-only: submissions go through the GitHub API with GIT_KB_TOKEN.
set -euo pipefail

export QF_DIR="${QF_DIR:-/data/question-factory}"
export QF_AUTO_PULL=1

if [ ! -d "$QF_DIR/.git" ]; then
  git clone --depth 1 https://github.com/bugignore/question-factory.git "$QF_DIR"
fi
if [ -z "${GIT_KB_TOKEN:-}" ]; then
  echo "WARNING: GIT_KB_TOKEN not set - submitting notes and questions will fail." >&2
fi

# Course notes live in their own repository, so what the server writes survives a restart.
if [ -n "${KB_REPO:-}" ]; then
  # the token is read from the environment on each use, never written to disk
  git config --global credential.helper '!f() { echo username=x-access-token; echo "password=${KB_TOKEN:-$GIT_KB_TOKEN}"; }; f'
  git config --global user.name content-writer-mcp
  git config --global user.email content-writer-mcp@users.noreply.github.com
  if [ ! -d /data/kb/.git ]; then
    git clone --depth 1 "https://github.com/$KB_REPO.git" /data/kb
  fi
  export KB_ROOT="/data/kb/${KB_SUBDIR:-knowledge-base}"
  export KB_GIT_SYNC=1
fi

cd /app
exec python server.py
