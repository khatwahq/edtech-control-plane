# shellcheck shell=bash
# shellcheck disable=SC2034 # MIRROR_PASSWORD and MIRROR_HASH are read by the scripts that source this file.
# The registry's `mirror` account (decision 34): its password for the worker's env, and its bcrypt hash for the
# ssh-worker's env, which keeps Zot's htpasswd line equal to it (backend/remote/registry.py). Sourced by
# generate-secrets.sh and add-mirror-secret.sh, never run.
#
#   mirror_secret_make
#
# Sets MIRROR_PASSWORD (32 random bytes, urlsafe base64 without padding: 43 characters) and MIRROR_HASH (its bcrypt
# hash, cost 6 like the per-deploy passwords: the password is random, so the cost guards nothing and Zot pays it on
# every request). Returns 0, or 2 with a message on stderr when no bcrypt tool is found. The password reaches the tool
# on its stdin (a shell builtin writes it), never on a command line. The tool: python3 with the bcrypt module, else
# htpasswd (Ubuntu: apt-get install -y apache2-utils).
MIRROR_HASH_PATTERN='^\$2[aby]\$(0[4-9]|[12][0-9]|3[01])\$[./A-Za-z0-9]{53}$'
MIRROR_PASSWORD_PATTERN='^[A-Za-z0-9_-]{43}$'

mirror_bcrypt() {
    if command -v python3 >/dev/null 2>&1 && python3 -I -c 'import bcrypt' >/dev/null 2>&1; then
        python3 -I -c 'import sys, bcrypt; print(bcrypt.hashpw(sys.stdin.buffer.read(), bcrypt.gensalt(rounds=6)).decode())'
    elif command -v htpasswd >/dev/null 2>&1; then
        htpasswd -niB -C 6 mirror | sed -n 's/^mirror://p'
    else
        return 2
    fi
}

mirror_secret_make() {
    MIRROR_PASSWORD="$(head -c 32 /dev/urandom | base64 | tr -d '\n=' | tr '+/' '-_')"
    MIRROR_HASH=""
    if ! [[ "$MIRROR_PASSWORD" =~ $MIRROR_PASSWORD_PATTERN ]]; then
        echo "ERROR: could not generate REGISTRY_MIRROR_PASSWORD" >&2
        return 2
    fi
    MIRROR_HASH="$(printf '%s' "$MIRROR_PASSWORD" | mirror_bcrypt)" || true
    if ! [[ "$MIRROR_HASH" =~ $MIRROR_HASH_PATTERN ]]; then
        MIRROR_PASSWORD=""
        MIRROR_HASH=""
        echo "ERROR: no bcrypt tool for the mirror's hash: install one (apt-get install -y apache2-utils), then run this again" >&2
        return 2
    fi
}
