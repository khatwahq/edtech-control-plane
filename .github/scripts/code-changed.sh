#!/usr/bin/env bash
# Prints "code=true" or "code=false" for a pull request: false only when EVERY changed file is documentation
# (anything under docs/, or any *.md file). On any doubt (an unknown base, a git error, no changed files) it prints
# "code=true", so every job runs. Used by .github/workflows/ci.yml's `changes` job; main always runs everything.
# --no-renames: a rename lists its old path too, so moving code into docs/ (or renaming x.py to x.md) is a code change.
# Usage: code-changed.sh <base sha> <head sha>
set -u
base="${1:-}"; head="${2:-}"
if [ -z "$base" ] || [ -z "$head" ]; then echo "code=true"; exit 0; fi
if ! from="$(git merge-base "$base" "$head" 2>/dev/null)"; then echo "code=true"; exit 0; fi
if ! files="$(git diff --no-renames --name-only "$from" "$head" 2>/dev/null)"; then echo "code=true"; exit 0; fi
if [ -z "$files" ]; then echo "code=true"; exit 0; fi
while IFS= read -r f; do
  case "$f" in
    docs/*|*.md) ;;
    *) echo "code=true"; exit 0 ;;
  esac
done <<< "$files"
echo "code=false"
