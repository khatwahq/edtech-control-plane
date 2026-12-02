/** Must match CSRF_COOKIE_NAME in backend/config/settings/base.py (a backend guard test checks this). */
export const CSRF_COOKIE_NAME = "__Host-cp_csrftoken";
export const CSRF_HEADER_NAME = "X-CSRFToken";

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS", "TRACE"]);

export function isUnsafeMethod(method: string | undefined): boolean {
  return !SAFE_METHODS.has((method ?? "GET").toUpperCase());
}

/** Reads the CSRF cookie. The session cookie itself is httpOnly and never visible here. */
export function readCsrfToken(cookieString: string = document.cookie): string | null {
  for (const part of cookieString.split(";")) {
    const [name, ...rest] = part.trim().split("=");
    if (name === CSRF_COOKIE_NAME) return decodeURIComponent(rest.join("="));
  }
  return null;
}
