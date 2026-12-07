#!/bin/bash
# Stand-in for the panel's bootstrap.sh in the throwaway SSH server: prints its arguments; `harden` and `close` remove
# the one-time bootstrap key line from root's authorized_keys, as the real ones do (WORKFLOWS.md §4).
set -u
printf '{"step":"bootstrap","status":"ok","mode":"%s","slug":"%s","domain":"%s"}\n' "${1:-}" "${2:-}" "${3:-}"
case "${1:-}" in
  harden|close) sed -i '/cp-bootstrap-/d' /root/.ssh/authorized_keys ;;
esac
exit 0
