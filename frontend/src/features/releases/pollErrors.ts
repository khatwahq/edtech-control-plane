/** What each poll error code means, in a sentence (releases.models ReleasePollState.ErrorCode). */
const POLL_ERRORS: Record<string, string> = {
  network: "The last check could not reach GitHub (a network error). The daily check will try again.",
  rate_limited: "GitHub refused the last check because of its rate limit. Wait before checking again.",
  unauthorized: "GitHub refused the panel's read token. Someone with access to the host has to replace it.",
  bad_response: "GitHub's answer could not be read, so nothing was recorded from it.",
  not_configured: "Release checks are not set up on this installation: no repository is configured on the host.",
};

/** The sentence for a poll error code, or undefined for a code this build does not know. */
export function pollErrorSentence(code: string | undefined): string | undefined {
  return code && Object.hasOwn(POLL_ERRORS, code) ? POLL_ERRORS[code] : undefined;
}
