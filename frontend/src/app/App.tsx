import { setupListeners } from "@reduxjs/toolkit/query/react";
import { useEffect, useState } from "react";
import { Provider } from "react-redux";
import { createBrowserRouter, RouterProvider } from "react-router";
import { toast } from "sonner";

import { Toaster } from "@/components/ui/toaster";
import { PreferencesProvider } from "@/i18n";
import { StepUpDialog } from "@/features/auth/StepUpDialog";
import { describeApiError } from "@/lib/api/errorMessages";
import { notifyUnauthorized, setUnauthorizedHandler } from "@/lib/api/session";
import { announceSignedOut, onSignedOutElsewhere } from "@/lib/api/signOutBroadcast";
import { loginPathFor } from "@/lib/safeNext";

import { routes } from "./router";
import { store } from "./store";

export function App() {
  const [router] = useState(() => createBrowserRouter(routes));

  // refetchOnFocus (the signed-in user, RequireAuth) needs the focus and online listeners
  useEffect(() => setupListeners(store.dispatch), []);

  useEffect(() => {
    setUnauthorizedHandler((code) => {
      const { pathname, search } = router.state.location;
      if (pathname === "/login") return;
      // the session cookie is shared: tell the other tabs, unless this very call came from one of them
      if (code !== "signed_out_elsewhere") announceSignedOut();
      if (code === "session_expired" || code === "session_ended" || code === "signed_out_elsewhere") {
        toast.info(describeApiError({ code }), { id: "session-expired" });
      }
      // The login page empties the API cache when it mounts (see LoginPage): not here, while pages are still mounted.
      void router.navigate(loginPathFor(pathname + search), { replace: true });
    });
    const stopListening = onSignedOutElsewhere(() => notifyUnauthorized("signed_out_elsewhere"));
    return () => {
      setUnauthorizedHandler(null);
      stopListening();
    };
  }, [router]);

  return (
    <Provider store={store}>
      <PreferencesProvider>
        <RouterProvider router={router} />
        <StepUpDialog />
        <Toaster />
      </PreferencesProvider>
    </Provider>
  );
}
