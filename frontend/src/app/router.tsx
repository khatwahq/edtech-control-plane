import type { RouteObject } from "react-router";

import { AppShell } from "@/components/layout/AppShell";
import { SecurityPage } from "@/features/account/SecurityPage";
import { EnrolPage } from "@/features/auth/EnrolPage";
import { ForgotPasswordPage } from "@/features/auth/ForgotPasswordPage";
import { LoginPage } from "@/features/auth/LoginPage";
import { ResetPasswordPage } from "@/features/auth/ResetPasswordPage";
import { RequireAuth } from "@/features/auth/RequireAuth";
import { NotFoundPage } from "@/pages/NotFoundPage";
import { OverviewPage } from "@/pages/OverviewPage";

export const routes: RouteObject[] = [
  { path: "/login", element: <LoginPage /> },
  { path: "/enrol", element: <EnrolPage /> },
  { path: "/forgot-password", element: <ForgotPasswordPage /> },
  { path: "/reset-password", element: <ResetPasswordPage /> },
  {
    element: <RequireAuth />,
    children: [
      {
        element: <AppShell />,
        children: [
          { index: true, element: <OverviewPage /> },
          { path: "account/security", element: <SecurityPage /> },
          { path: "*", element: <NotFoundPage /> },
        ],
      },
    ],
  },
];
