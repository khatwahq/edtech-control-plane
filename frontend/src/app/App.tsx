import { useEffect, useState } from "react";
import { Provider } from "react-redux";
import { createBrowserRouter, RouterProvider } from "react-router";

import { Toaster } from "@/components/ui/toaster";
import { api } from "@/lib/api/api";
import { setUnauthorizedHandler } from "@/lib/api/session";
import { loginPathFor } from "@/lib/safeNext";

import { routes } from "./router";
import { store } from "./store";

export function App() {
  const [router] = useState(() => createBrowserRouter(routes));

  useEffect(() => {
    setUnauthorizedHandler(() => {
      const { pathname, search } = router.state.location;
      if (pathname === "/login") return;
      void router.navigate(loginPathFor(pathname + search), { replace: true });
      store.dispatch(api.util.resetApiState());
    });
    return () => setUnauthorizedHandler(null);
  }, [router]);

  return (
    <Provider store={store}>
      <RouterProvider router={router} />
      <Toaster />
    </Provider>
  );
}
