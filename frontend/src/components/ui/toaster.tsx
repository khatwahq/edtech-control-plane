import { Toaster as SonnerToaster } from "sonner";

import { useT } from "@/i18n";

/**
 * Every toast in the panel, in the spec's style: 340 px wide, radius 12, a 1 px line and the floating shadow, in the
 * bottom corner at the end of the line (right in English, left in Arabic). The reminder toast with an eyebrow and
 * buttons is components/ds/Toast.
 */
export function Toaster() {
  const { dir, t } = useT();
  return (
    <SonnerToaster position={dir === "rtl" ? "bottom-left" : "bottom-right"} dir={dir} closeButton duration={6000} style={{ "--width": "340px" } as React.CSSProperties}
      containerAriaLabel={t("toast.region")}
      toastOptions={{
        classNames: {
          toast: "!rounded-xl !border !border-line-panel !bg-surface !px-4 !py-3.5 !text-t1 !shadow-float !font-sans",
          title: "!text-row !font-medium",
          description: "!text-meta !text-t3",
          success: "[&_[data-icon]]:text-positive",
          error: "[&_[data-icon]]:text-danger",
        },
      }} />
  );
}
