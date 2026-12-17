import { Toaster as SonnerToaster } from "sonner";

export function Toaster() {
  return <SonnerToaster position="top-right" closeButton duration={6000} toastOptions={{
    classNames: {
      toast: "!rounded-lg !border !border-ui-line !bg-ui-card !px-4 !py-3 !text-ui-ink !shadow-lg",
      success: "[&_[data-icon]]:text-ui-good",
      error: "[&_[data-icon]]:text-ui-bad",
    },
  }} />;
}
