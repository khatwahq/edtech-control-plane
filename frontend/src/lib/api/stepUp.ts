/**
 * Step-up (SECURITY_AND_PERMISSIONS.md §5.1): when the server answers `403 step_up_required`, the base query asks
 * the registered handler (the StepUpDialog, mounted once in App) for a fresh TOTP for that purpose, then retries the
 * request once. The proof lives on the server only, bound to one purpose and used once; nothing is kept here.
 */
type StepUpHandler = (purpose: string) => Promise<boolean>;

let stepUpHandler: StepUpHandler | null = null;

export function setStepUpHandler(handler: StepUpHandler | null): void {
  stepUpHandler = handler;
}

let stepUpCanceller: ((purpose: string) => void) | null = null;

export function setStepUpCanceller(canceller: ((purpose: string) => void) | null): void {
  stepUpCanceller = canceller;
}

export async function requestStepUp(purpose: string): Promise<boolean> {
  return stepUpHandler ? stepUpHandler(purpose) : false;
}

/**
 * Closes the open question for this purpose as cancelled, so that its request is never sent. For a page whose requests end with it (see
 * `whileOpen` of the base query); nothing happens when another question, or none, is open.
 */
export function cancelStepUp(purpose: string): void {
  stepUpCanceller?.(purpose);
}
