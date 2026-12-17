/**
 * The sound of a due follow-up (PR C-B): one short tone made in code with the Web Audio API (an oscillator and an
 * envelope, about 0.4 s), so there is no audio file and no licence to carry. It plays ONCE and never loops, and only after
 * the person has touched the page (the browser's autoplay rule), and only when the person's own switch is on.
 */

export const TONE_SECONDS = 0.4;

let touched = false;
let listening = false;
const EVENTS = ["pointerdown", "keydown", "touchstart"] as const;

function markTouched() {
  touched = true;
  for (const name of EVENTS) window.removeEventListener(name, markTouched);
  listening = false;
}

/** Start noticing the first touch of the page (idempotent). */
export function watchForInteraction() {
  if (touched || listening || typeof window === "undefined") return;
  if (navigator.userActivation?.hasBeenActive) { touched = true; return; }
  listening = true;
  for (const name of EVENTS) window.addEventListener(name, markTouched, { passive: true });
}

// the page is watched from the moment this module loads (the first thing the panel does), not from the first poll
watchForInteraction();

export function hasInteracted(): boolean {
  return touched || Boolean(typeof navigator !== "undefined" && navigator.userActivation?.hasBeenActive);
}

/** For tests only: forget that the page was touched. */
export function resetInteraction() {
  touched = false;
  if (listening) for (const name of EVENTS) window.removeEventListener(name, markTouched);
  listening = false;
  watchForInteraction();
}

let context: AudioContext | null = null;

/** Whether a tone may play now: the person's switch is on and the page has been touched. */
export function mayPlay(switchOn: boolean | undefined): boolean {
  return switchOn === true && hasInteracted();
}

/** Plays the tone once; false when the browser has no Web Audio or refused it. Never loops. */
export function playDueTone(): boolean {
  try {
    const Audio = window.AudioContext;
    if (!Audio) return false;
    context ??= new Audio();
    if (context.state === "suspended") context.resume().catch(() => undefined); // a refused resume is no error: no tone, nothing else
    const start = context.currentTime;
    const oscillator = context.createOscillator();
    const gain = context.createGain();
    oscillator.type = "sine";
    oscillator.frequency.setValueAtTime(880, start);
    oscillator.frequency.setValueAtTime(1175, start + TONE_SECONDS / 2);
    gain.gain.setValueAtTime(0.0001, start);
    gain.gain.exponentialRampToValueAtTime(0.25, start + 0.03);
    gain.gain.exponentialRampToValueAtTime(0.0001, start + TONE_SECONDS);
    oscillator.connect(gain);
    gain.connect(context.destination);
    oscillator.start(start);
    oscillator.stop(start + TONE_SECONDS);
    return true;
  } catch {
    return false;
  }
}
