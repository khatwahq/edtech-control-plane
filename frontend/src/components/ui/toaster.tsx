import { Toaster as SonnerToaster } from "sonner";

/** Mounted once in App. The one toast library of the app (ARCHITECTURE.md §8): call `toast` from "sonner". */
export function Toaster() {
  return <SonnerToaster position="top-right" richColors closeButton duration={6000} />;
}
