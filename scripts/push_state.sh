#!/usr/bin/env bash
# Commit state.db to the orphan `state` branch so the next run (on a fresh runner) can restore it.
set -euo pipefail
[ -s state.db ] || { echo "no state.db to save"; exit 0; }
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
tmp=$(mktemp -d)
trap 'git worktree remove --force "$tmp" 2>/dev/null || true' EXIT
if git ls-remote --exit-code --heads origin state >/dev/null 2>&1; then
  git fetch -q origin state
  git worktree add -q --detach "$tmp" FETCH_HEAD
else
  git worktree add -q --orphan "$tmp"
fi
cp state.db "$tmp/state.db"
git -C "$tmp" add state.db
git -C "$tmp" commit -qm "state: $(date -u +%Y-%m-%dT%H:%MZ)" || { echo "state unchanged"; exit 0; }
git -C "$tmp" push -q origin HEAD:refs/heads/state
