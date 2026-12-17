import type { ReactNode } from "react";
import { toast } from "sonner";

import { ToastCard } from "./Toast";

/** Shows a ToastCard. `actions` is a function of the toast's own `dismiss`, so a button can close it. */
export function showToast(props: Omit<Parameters<typeof ToastCard>[0], "actions"> & { actions?: (dismiss: () => void) => ReactNode; id?: string | number; duration?: number }) {
  const { actions, id, duration, ...card } = props;
  return toast.custom((toastId) => <ToastCard {...card} actions={actions?.(() => toast.dismiss(toastId))} />, { id, duration: duration ?? Infinity });
}
