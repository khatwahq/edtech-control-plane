/**
 * Single-use links carry their token in the URL fragment (`#token=...`), which browsers never send to a server, so
 * it is in no server log and no Referer header. Read it once, then remove it from the address bar and history.
 */
export function takeLinkToken(): string | null {
  const match = /(?:^#|&)token=([^&]+)/.exec(window.location.hash);
  const token = match?.[1];
  if (!token) return null;
  window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
  try {
    return decodeURIComponent(token);
  } catch {
    return null;
  }
}
