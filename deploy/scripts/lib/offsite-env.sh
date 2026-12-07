# shellcheck shell=bash
# shellcheck disable=SC2034 # OFFSITE_PROBLEM is read by the scripts that source this file.
# The ONE reader of the off-site copy's settings for offsite.sh and offsite-drill.sh: sourced, never run. It needs
# lib/env-file.sh sourced first. The file is read as text with env_read, never sourced or executed.
#
#   offsite_load FILE
#
# Returns 0 and exports RESTIC_REPOSITORY, RESTIC_PASSWORD_FILE and, when set, AWS_ACCESS_KEY_ID,
# AWS_SECRET_ACCESS_KEY and AWS_DEFAULT_REGION, and nothing else. Every RESTIC_* and AWS_* variable inherited from the
# caller is removed first, so only the file decides the target and the credentials.
# Returns 1 when FILE does not exist (the off-site copy is not configured: nothing to do).
# Returns 2 when FILE or the password file it names is unsafe or malformed: OFFSITE_PROBLEM says why, and never
# contains a value from either file.
#
# Safe means: a regular file (not a symbolic link), owned by the user running the script (root on the server), with no
# permission for group or others (mode 600 or 400).

offsite_private_file() {
    local file="$1" what="$2"
    if [ -L "$file" ]; then
        OFFSITE_PROBLEM="$what $file is a symbolic link (point to the file itself)"
        return 2
    fi
    if [ ! -f "$file" ]; then
        OFFSITE_PROBLEM="$what $file is not a regular file"
        return 2
    fi
    if [ -z "$(find "$file" -prune -user "$(id -u)")" ]; then
        OFFSITE_PROBLEM="$what $file is not owned by the user running this script (root on the server)"
        return 2
    fi
    if [ -n "$(find "$file" -prune \( -perm -040 -o -perm -020 -o -perm -010 -o -perm -004 -o -perm -002 -o -perm -001 \))" ]; then
        OFFSITE_PROBLEM="$what $file can be read or written by group or others (chmod 600 $file)"
        return 2
    fi
    if [ ! -r "$file" ] || [ ! -s "$file" ]; then
        OFFSITE_PROBLEM="$what $file is empty or cannot be read"
        return 2
    fi
    return 0
}

offsite_load() {
    local file="$1" name rc repository password_file key_id secret region
    OFFSITE_PROBLEM=""
    if [ ! -e "$file" ] && [ ! -L "$file" ]; then
        return 1
    fi
    offsite_private_file "$file" "the settings file" || return 2

    # A password in the file itself, or a command that prints one, is refused: the password lives in its own file.
    for name in RESTIC_PASSWORD RESTIC_PASSWORD_COMMAND RESTIC_REPOSITORY_FILE; do
        rc=0
        env_read "$file" "$name" || rc=$?
        if [ "$rc" -ne 1 ]; then
            OFFSITE_PROBLEM="$name is set in $file: only RESTIC_REPOSITORY and RESTIC_PASSWORD_FILE are used (remove the line)"
            return 2
        fi
    done

    for name in RESTIC_REPOSITORY RESTIC_PASSWORD_FILE; do
        rc=0
        env_read "$file" "$name" || rc=$?
        if [ "$rc" -eq 2 ]; then
            OFFSITE_PROBLEM="$name in $file $ENV_PROBLEM"
            return 2
        fi
        if [ "$rc" -eq 1 ] || [ -z "$ENV_VALUE" ]; then
            OFFSITE_PROBLEM="$name is missing or empty in $file"
            return 2
        fi
        case "$name" in
            RESTIC_REPOSITORY) repository="$ENV_VALUE" ;;
            RESTIC_PASSWORD_FILE) password_file="$ENV_VALUE" ;;
        esac
    done
    case "$repository" in
        *"<"* | *">"*)
            OFFSITE_PROBLEM="RESTIC_REPOSITORY in $file still holds a <placeholder>: the storage target is not chosen yet"
            return 2
            ;;
        *://*@*)
            OFFSITE_PROBLEM="RESTIC_REPOSITORY in $file carries a user or password: put the keys on their own lines"
            return 2
            ;;
    esac
    case "$password_file" in
        /*) ;;
        *)
            OFFSITE_PROBLEM="RESTIC_PASSWORD_FILE in $file must be an absolute path"
            return 2
            ;;
    esac
    offsite_private_file "$password_file" "the password file" || return 2

    key_id="" secret="" region=""
    for name in AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_DEFAULT_REGION; do
        rc=0
        env_read "$file" "$name" || rc=$?
        if [ "$rc" -eq 2 ]; then
            OFFSITE_PROBLEM="$name in $file $ENV_PROBLEM"
            return 2
        fi
        case "$name" in
            AWS_ACCESS_KEY_ID) key_id="$ENV_VALUE" ;;
            AWS_SECRET_ACCESS_KEY) secret="$ENV_VALUE" ;;
            AWS_DEFAULT_REGION) region="$ENV_VALUE" ;;
        esac
    done
    case "$repository" in
        s3:*)
            if [ -z "$key_id" ] || [ -z "$secret" ]; then
                OFFSITE_PROBLEM="AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY are both needed in $file for an s3: repository"
                return 2
            fi
            case "$key_id$secret" in
                *"<"* | *">"*)
                    OFFSITE_PROBLEM="the S3 keys in $file still hold a <placeholder>"
                    return 2
                    ;;
            esac
            ;;
    esac

    # Only the file decides: nothing inherited from cron or a shell can change the target or the credentials.
    for name in $(compgen -e); do
        case "$name" in
            RESTIC_* | AWS_*) unset "$name" ;;
        esac
    done
    export RESTIC_REPOSITORY="$repository" RESTIC_PASSWORD_FILE="$password_file"
    if [ -n "$key_id" ]; then export AWS_ACCESS_KEY_ID="$key_id"; fi
    if [ -n "$secret" ]; then export AWS_SECRET_ACCESS_KEY="$secret"; fi
    if [ -n "$region" ]; then export AWS_DEFAULT_REGION="$region"; fi
    return 0
}
