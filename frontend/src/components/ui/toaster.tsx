import { Toaster as SonnerToaster } from "sonner";

export function Toaster() {
  return <SonnerToaster position="top-right" closeButton duration={6000} toastOptions={{
    classNames: {
      toast: "!rounded-lg !border-0 !bg-white !px-4 !py-3 !text-gray-900 !shadow-lg",
      success: "[&_[data-icon]]:text-green-600",
      error: "[&_[data-icon]]:text-red-600",
    },
  }} />;
}
