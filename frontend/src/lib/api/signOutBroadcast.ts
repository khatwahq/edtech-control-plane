/**
 * Sign-out reaches every open tab of the panel. One tab cannot empty another tab's memory, so a sign-out (or a
 * session the server ended) is announced on a BroadcastChannel and every other tab goes to the login page, which
 * empties its API cache (client contacts included). The message is a fixed word: no id, token or personal data. A
 * channel is a live message between tabs of this origin, not storage: nothing is kept.
 */
const CHANNEL = "control-plane-session";
const SIGNED_OUT = "signed-out";

export function announceSignedOut(): void {
  if (typeof BroadcastChannel === "undefined") return;
  const channel = new BroadcastChannel(CHANNEL);
  channel.postMessage(SIGNED_OUT);
  channel.close();
}

/** Calls `handler` when another tab signs out. Returns the function that stops listening. */
export function onSignedOutElsewhere(handler: () => void): () => void {
  if (typeof BroadcastChannel === "undefined") return () => {};
  const channel = new BroadcastChannel(CHANNEL);
  channel.onmessage = (event: MessageEvent) => {
    if (event.data === SIGNED_OUT) handler();
  };
  return () => channel.close();
}

/**
 * How the signed-in user (`/api/me/`) is kept fresh: asked again whenever the tab regains focus and, in a browser
 * without BroadcastChannel (where another tab's sign-out cannot reach this one), every 60 s as well, so an ended session
 * is found within a minute by its 401 and the tab goes to the login page, which empties the cache.
 */
export function signedInRefresh(): { refetchOnFocus: true; pollingInterval: number } {
  return { refetchOnFocus: true, pollingInterval: typeof BroadcastChannel === "undefined" ? 60_000 : 0 };
}
