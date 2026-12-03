import { useEffect, useState } from "react";
import { Provider } from "react-redux";
import { createBrowserRouter, RouterProvider } from "react-router";
import { toast } from "sonner";

import { Toaster } from "@/components/ui/toaster";
import { StepUpDialog } from "@/features/auth/StepUpDialog";
import { api } from "@/lib/api/api";
import { describeApiError } from "@/lib/api/errorMessages";
import { setUnauthorizedHandler } from "@/lib/api/session";
import { loginPathFor } from "@/lib/safeNext";

import { routes } from "./router";
import { store } from "./store";

export function App() {
  const [router] = useState(() => createBrowserRouter(routes));

  useEffect(() => {
    setUnauthorizedHandler((code) => {
      const { pathname, search } = router.state.location;
      if (pathname === "/login") return;
      if (code === "session_expired" || code === "session_ended") {
        toast.info(describeApiError({ code }), { id: "session-expired" });
      }
      void router.navigate(loginPathFor(pathname + search), { replace: true });
      store.dispatch(api.util.resetApiState());
    });
    return () => setUnauthorizedHandler(null);
  }, [router]);

  return (
    <Provider store={store}>
      <RouterProvider router={router} />
      <StepUpDialog />
      <Toaster />
    </Provider>
  );
}
