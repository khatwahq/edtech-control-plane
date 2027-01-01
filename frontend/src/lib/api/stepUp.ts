/**
 * Step-up (SECURITY_AND_PERMISSIONS.md §5.1): when the server answers `403 step_up_required`, the base query asks
 * the registered handler (the StepUpDialog, mounted once in App) for a fresh TOTP for that purpose, then retries the
 * request once. `wanted` is aborted when the form that asked is gone (its client was left): the dialog goes too, and the
 * request is not retried. The proof lives on the server only, bound to one purpose and used once; nothing is kept here.
 */
type StepUpHandler = (purpose: string, wanted?: AbortSignal) => Promise<boolean>;

let stepUpHandler: StepUpHandler | null = null;

export function setStepUpHandler(handler: StepUpHandler | null): void {
  stepUpHandler = handler;
}

export async function requestStepUp(purpose: string, wanted?: AbortSignal): Promise<boolean> {
  if (!stepUpHandler || wanted?.aborted) return false;
  return wanted ? await stepUpHandler(purpose, wanted) && !wanted.aborted : stepUpHandler(purpose);
}
