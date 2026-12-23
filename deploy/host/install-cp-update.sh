#!/bin/bash -p
# Installs the self-update dispatcher on the panel's server: run ONCE, by hand, as root, from the checkout, after the
# server's owner agrees (docs/design/panel-self-update.md). Run it again only to change the dispatcher or its units.
# No update ever runs it. To remove: systemctl disable --now cp-update.path
set -euo pipefail
umask 022

# Fixed values (the tests rewrite these paths in a copy).
readonly REPO=/opt/control-plane
readonly LIB_DIR=/usr/local/lib/cp-update
readonly UNIT_DIR=/etc/systemd/system
readonly BASE=/var/lib/cp-update
readonly LOG_DIR=/var/log/cp-update
readonly PIN_DIR=/etc/cp-update
readonly DOCKER_CONFIG=/etc/docker/daemon.json
readonly OWNER_UID=0
# The uid and gid of the image's "cpworker" user (backend/Dockerfile): the only account that may write requests.
readonly WORKER_UID=10871

fail() { echo "install-cp-update: $*" >&2; exit 1; }

[ "$#" -eq 0 ] || fail "takes no argument"
[ "$(id -u)" = "$OWNER_UID" ] || fail "run it as root"
for tool in systemctl getent git flock stat find ssh-keygen; do
    command -v "$tool" >/dev/null 2>&1 || fail "$tool is not installed"
done

source_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
[ "$source_dir" = "$REPO/deploy/host" ] || fail "run it from $REPO/deploy/host"
# What is installed as root must come from files only root can change.
bad="$(find "$(dirname "$REPO")" -maxdepth 0 \( ! -uid "$OWNER_UID" -o -perm -020 -o -perm -002 \) -print)"
[ -z "$bad" ] || fail "the folder holding $REPO is not root-only"
bad="$(find "$REPO" \( ! -uid "$OWNER_UID" -o \( ! -type l \( -perm -020 -o -perm -002 \) \) \) -print)"
[ -z "$bad" ] || fail "$REPO has files that are not root's, or that others can write; first: ${bad%%$'\n'*}"

# An account of the host with this uid or gid could write requests.
! getent passwd "$WORKER_UID" >/dev/null || fail "a host account already has uid $WORKER_UID"
! getent group "$WORKER_UID" >/dev/null || fail "a host group already has gid $WORKER_UID"
# With user-namespace remapping the container's uid is another host uid.
if [ -f "$DOCKER_CONFIG" ] && grep -q 'userns-remap' "$DOCKER_CONFIG"; then
    fail "docker uses userns-remap: the inbox owner would not be the worker"
fi

install -d -m 0755 "$LIB_DIR" "$UNIT_DIR"
install -m 0755 "$source_dir/cp-update-dispatch" "$LIB_DIR/cp-update-dispatch"
install -m 0644 "$source_dir/cp-update.path" "$UNIT_DIR/cp-update.path"
install -m 0644 "$source_dir/cp-update.service" "$UNIT_DIR/cp-update.service"
install -d -m 0755 "$BASE" "$BASE/outbox"
install -d -m 0700 "$BASE/inbox" "$BASE/taken" "$LOG_DIR"
chown "$WORKER_UID:$WORKER_UID" "$BASE/inbox"
# The owner writes the release public key here by hand (docs/design/panel-release-signing.md); never from the checkout.
install -d -m 0755 "$PIN_DIR"

systemctl daemon-reload
systemctl enable --now cp-update.path

echo "Installed. sha256 of the installed files (the panel shows the dispatcher's):"
for file in "$LIB_DIR/cp-update-dispatch" "$UNIT_DIR/cp-update.path" "$UNIT_DIR/cp-update.service"; do
    { sha256sum -- "$file" 2>/dev/null || shasum -a 256 -- "$file"; }
done
[ -s "$PIN_DIR/release_signers" ] \
    || echo "NOTE: $PIN_DIR/release_signers is absent: every request is refused (unsigned_release) until you write it."
