# shellcheck shell=bash
# shellcheck disable=SC2034 # ENV_VALUE, ENV_QUOTED and ENV_PROBLEM are read by the scripts that source this file.
# The ONE reader of deploy/.env for the deploy scripts (check-env.sh, env-value.sh, backup.sh): sourced, never run.
# The file is read as text, never sourced or executed. The rules follow what docker compose reads from the same file,
# and anything compose would read differently from what the line seems to say is reported instead of guessed at.
#
#   env_read FILE NAME
#
# Sets ENV_VALUE (the value), ENV_QUOTED (1 if the value was written in one pair of quotes, else 0) and ENV_PROBLEM.
# Returns 0 when NAME is set by exactly one well-formed line, 1 when no line sets it, 2 when the line is malformed:
# ENV_PROBLEM then says why, in words that follow the name ("PANEL_MODE is written on 2 lines ..."), and never
# contains the value (it may be a secret).
#
# Malformed: the name written on more than one line; a line that sets it with leading spaces or "export " (compose and
# these scripts would disagree on it); a carriage return (a file saved with Windows line endings); an unmatched quote;
# an inline comment after an unquoted value (compose cuts the value at " #").
env_read() {
    local file="$1" name="$2" exact lookalike raw
    ENV_VALUE=""
    ENV_QUOTED=0
    ENV_PROBLEM=""
    exact="$(grep -c "^$name=" "$file" || true)"
    lookalike="$(grep -cE "^[[:space:]]*(export[[:space:]]+)?$name=" "$file" || true)"
    if [ "$lookalike" -gt "$exact" ]; then
        ENV_PROBLEM="is written with leading spaces or \"export\" (start the line with $name=)"
        return 2
    fi
    [ "$exact" -gt 0 ] || return 1
    if [ "$exact" -gt 1 ]; then
        ENV_PROBLEM="is written on $exact lines (keep exactly one)"
        return 2
    fi
    raw="$(grep "^$name=" "$file" | cut -d= -f2-)"
    case "$raw" in
        *$'\r'*)
            ENV_PROBLEM="ends in a carriage return (the file was saved with Windows line endings)"
            return 2
            ;;
    esac
    if [[ "$raw" =~ ^\'([^\']*)\'$ || "$raw" =~ ^\"([^\"]*)\"$ ]]; then
        ENV_VALUE="${BASH_REMATCH[1]}"
        ENV_QUOTED=1
        return 0
    fi
    case "$raw" in
        *\'* | *\"*)
            ENV_PROBLEM="has an unmatched quote (quote the whole value, or none of it)"
            return 2
            ;;
    esac
    if [[ "$raw" =~ [[:space:]]# ]]; then
        ENV_PROBLEM="has a comment after the value (put comments on a line of their own)"
        return 2
    fi
    ENV_VALUE="$raw"
    return 0
}
