#!/bin/bash
# Stand-in for the platform's deploy.sh in the throwaway SSH server: prints what it received as JSON lines and changes
# nothing. With --dry-run stdin is not read; otherwise it reads one line (the registry password) and prints only its
# length, never the value.
set -u
version=${1:-}
if [ "${2:-}" = "--dry-run" ]; then
  printf '{"step":"preflight","status":"ok","version":"%s"}\n' "$version"
  printf '{"status":"dry-run","version":"%s","exit_code":0}\n' "$version"
  exit 0
fi
IFS= read -r password || true
printf '{"step":"stdin","status":"ok","bytes":%d}\n' "${#password}"
printf '{"status":"deployed","version":"%s","exit_code":0}\n' "$version"
exit 0
