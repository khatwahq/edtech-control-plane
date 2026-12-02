/**
 * What happens when the server says the session is gone (401). The app registers one handler at start-up
 * (src/app/App.tsx): it clears cached data and goes to the login page with a safe `next`. There is no token
 * refresh: sessions are server-side cookies (decision 9).
 */
type Handler = (code: string) => void;

let unauthorizedHandler: Handler | null = null;

export function setUnauthorizedHandler(handler: Handler | null): void {
  unauthorizedHandler = handler;
}

/** `code` is `session_expired` when a session existed and ended (revoked, idle, absolute, other browser). */
export function notifyUnauthorized(code = "not_authenticated"): void {
  unauthorizedHandler?.(code);
}
