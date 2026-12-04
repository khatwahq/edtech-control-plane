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
