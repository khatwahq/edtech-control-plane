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

export async function requestStepUp(purpose: string): Promise<boolean> {
  return stepUpHandler ? stepUpHandler(purpose) : false;
}
