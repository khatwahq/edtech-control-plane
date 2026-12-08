#!/usr/bin/env bash
# Creates the production env file (default: deploy/.env) from deploy/env.example, with strong random values for the
# generated secrets. Run it ON the server, once, as root (deploy/RUNBOOK.md step 8).
#
#   deploy/scripts/generate-secrets.sh [path-to-env-file]
#
# - Refuses to run if the env file already exists (it never overwrites, never edits an existing file).
# - The file is created mode 0600, owned by the user who runs the script.
# - Prints variable NAMES only, never a value. Secret values never appear on a command line (they travel through the
#   environment of one awk process), so they are not visible in the process list.
#
# Exit codes: 0 created; 1 the env file already exists; 2 usage or environment problem (missing tool, template, directory).
set -euo pipefail
umask 077

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
deploy_dir="$(dirname "$script_dir")"
template="$deploy_dir/env.example"
target="${1:-$deploy_dir/.env}"

fail() { echo "ERROR: $2" >&2; exit "$1"; }

[ "$#" -le 1 ] || fail 2 "usage: $0 [path-to-env-file]"
for tool in head base64 od tr awk ln mktemp sed; do
    command -v "$tool" >/dev/null 2>&1 || fail 2 "the tool '$tool' is missing"
done
[ -r "$template" ] || fail 2 "template not found: $template"
target_dir="$(dirname "$target")"
[ -d "$target_dir" ] || fail 2 "directory not found: $target_dir"
if [ -e "$target" ] || [ -L "$target" ]; then
    fail 1 "$target already exists. Nothing was changed. This script never overwrites secrets. If you really need new
       secrets, read deploy/RUNBOOK.md, 'Starting over' (it destroys the database)."
fi

# Random values from the kernel's CSPRNG. Only characters that need no quoting in an env file: [A-Za-z0-9_-=].
urlsafe_b64() { head -c "$1" /dev/urandom | base64 | tr -d '\n' | tr '+/' '-_'; }
hex() { head -c "$1" /dev/urandom | od -An -v -tx1 | tr -d ' \n'; }

# DJANGO_SECRET_KEY: 64 random bytes, urlsafe base64 without padding (86 characters; prod.py requires 50+).
secret_key="$(urlsafe_b64 64 | tr -d '=')"
# DATA_KEK: exactly 32 random bytes, canonical urlsafe base64 WITH padding (44 characters), the format vault.parse_kek
# accepts.
data_kek="$(urlsafe_b64 32)"
# SSH_KEK (phase 3 PR 3e): the same format, a different key; only the ssh-worker gets it (deploy/compose.prod.yml).
ssh_kek="$(urlsafe_b64 32)"
# SIGN_KEK (decision 36): the same format, a third key; only the signer gets it (deploy/compose.prod.yml).
sign_kek="$(urlsafe_b64 32)"
# POSTGRES_PASSWORD (owner) and POSTGRES_APP_PASSWORD (runtime role): 32 random bytes each, as hex (64 characters).
pg_password="$(hex 32)"
pg_app_password="$(hex 32)"

[ "${#secret_key}" -eq 86 ] || fail 2 "could not generate DJANGO_SECRET_KEY"
[ "${#data_kek}" -eq 44 ] || fail 2 "could not generate DATA_KEK"
[ "${#ssh_kek}" -eq 44 ] && [ "$ssh_kek" != "$data_kek" ] || fail 2 "could not generate SSH_KEK"
[ "${#sign_kek}" -eq 44 ] && [ "$sign_kek" != "$data_kek" ] && [ "$sign_kek" != "$ssh_kek" ] || fail 2 "could not generate SIGN_KEK"
[ "${#pg_password}" -eq 64 ] || fail 2 "could not generate POSTGRES_PASSWORD"
[ "${#pg_app_password}" -eq 64 ] && [ "$pg_app_password" != "$pg_password" ] || fail 2 "could not generate POSTGRES_APP_PASSWORD"
# REGISTRY_MIRROR_PASSWORD (the worker's) and REGISTRY_MIRROR_HTPASSWD_HASH (its bcrypt hash, the ssh-worker's; it
# contains "$", so it is written in single quotes): decision 34, lib/mirror-secret.sh.
# shellcheck source=lib/mirror-secret.sh
. "$script_dir/lib/mirror-secret.sh"
mirror_secret_make || exit 2

tmp="$(mktemp "$target_dir/.env.tmp.XXXXXX")"
trap 'rm -f "$tmp"' EXIT

# Copy the template and fill exactly these nine lines. Every other line stays as in the template.
GS_SECRET_KEY="$secret_key" GS_DATA_KEK="$data_kek" GS_SSH_KEK="$ssh_kek" GS_SIGN_KEK="$sign_kek" GS_PG_PASSWORD="$pg_password" \
GS_PG_APP_PASSWORD="$pg_app_password" GS_MIRROR_PASSWORD="$MIRROR_PASSWORD" GS_MIRROR_HASH="$MIRROR_HASH" awk '
    /^DJANGO_SECRET_KEY=$/ { print "DJANGO_SECRET_KEY=" ENVIRON["GS_SECRET_KEY"]; n++; next }
    /^DATA_KEK=$/          { print "DATA_KEK=" ENVIRON["GS_DATA_KEK"]; n++; next }
    /^DATA_KEK_ID=$/       { print "DATA_KEK_ID=1"; n++; next }
    /^SSH_KEK=$/           { print "SSH_KEK=" ENVIRON["GS_SSH_KEK"]; n++; next }
    /^SIGN_KEK=$/          { print "SIGN_KEK=" ENVIRON["GS_SIGN_KEK"]; n++; next }
    /^POSTGRES_PASSWORD=$/ { print "POSTGRES_PASSWORD=" ENVIRON["GS_PG_PASSWORD"]; n++; next }
    /^POSTGRES_APP_PASSWORD=$/ { print "POSTGRES_APP_PASSWORD=" ENVIRON["GS_PG_APP_PASSWORD"]; n++; next }
    /^REGISTRY_MIRROR_PASSWORD=$/ { print "REGISTRY_MIRROR_PASSWORD=" ENVIRON["GS_MIRROR_PASSWORD"]; n++; next }
    /^REGISTRY_MIRROR_HTPASSWD_HASH=$/ { print "REGISTRY_MIRROR_HTPASSWD_HASH=\047" ENVIRON["GS_MIRROR_HASH"] "\047"; n++; next }
    { print }
    END { if (n != 9) exit 3 }
' "$template" > "$tmp" || fail 2 "the template does not have the nine expected empty lines"
unset secret_key data_kek ssh_kek sign_kek pg_password pg_app_password MIRROR_PASSWORD MIRROR_HASH
chmod 0600 "$tmp"

# ln (not mv) fails if the target appeared meanwhile: the file is published only if nothing is there.
ln "$tmp" "$target" 2>/dev/null || fail 1 "$target already exists. Nothing was changed."
rm -f "$tmp"
trap - EXIT

echo "Created $target (mode $(stat -c '%a' "$target" 2>/dev/null || stat -f '%Lp' "$target"))."
echo "Generated (values not shown): DJANGO_SECRET_KEY DATA_KEK DATA_KEK_ID SSH_KEK SIGN_KEK POSTGRES_PASSWORD POSTGRES_APP_PASSWORD"
echo "  REGISTRY_MIRROR_PASSWORD REGISTRY_MIRROR_HTPASSWD_HASH"
echo "Copy DATA_KEK, SSH_KEK and SIGN_KEK to your offline password manager now (RUNBOOK step 10): a backup cannot be read without them."
echo "Fill in by hand (nano $target):"
echo "  required: PANEL_DOMAIN HOOKS_DOMAIN REGISTRY_DOMAIN EMAIL_HOST EMAIL_HOST_USER EMAIL_HOST_PASSWORD DEFAULT_FROM_EMAIL"
echo "  required: TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID (critical alerts; the backend does not start without them)"
echo "  recommended: RELEASES_GITHUB_REPO (empty: the release poll records not_configured)"
echo "  optional: PANEL_ALLOWED_IPS RELEASES_GITHUB_TOKEN EMAIL_PORT (default 587) and the other [optional] lines"
echo "  for the GHCR mirror, if the platform's packages are private: GHCR_USERNAME GHCR_TOKEN (deploy/RUNBOOK.md)"
echo "Then run: deploy/scripts/check-env.sh"
