/**
 * Returns `candidate` only if it is a same-origin relative path ("/..." but not "//..." or "/\..."),
 * otherwise `fallback`. Used for the `next` parameter of the login redirect (SECURITY_AND_PERMISSIONS.md §2).
 */
export function safeNext(candidate: string | null | undefined, fallback = "/"): string {
  if (!candidate || candidate.length > 2048) return fallback;
  if (!candidate.startsWith("/") || candidate.startsWith("//") || candidate.startsWith("/\\")) return fallback;
  // Control characters and backslashes can make browsers read a path as another origin.
  for (const char of candidate) {
    const code = char.charCodeAt(0);
    if (code < 0x20 || code === 0x7f || char === "\\") return fallback;
  }
  try {
    const resolved = new URL(candidate, window.location.origin);
    if (resolved.origin !== window.location.origin) return fallback;
    return resolved.pathname + resolved.search + resolved.hash;
  } catch {
    return fallback;
  }
}

export function loginPathFor(currentPath: string): string {
  const next = safeNext(currentPath, "/");
  return next === "/" ? "/login" : `/login?next=${encodeURIComponent(next)}`;
}
