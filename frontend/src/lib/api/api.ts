import { createApi } from "@reduxjs/toolkit/query/react";

import { baseQuery } from "./baseQuery";

/**
 * The signed-in staff user as the server sees them. Permissions come from the server only; the UI uses them to
 * hide what the user cannot do, and the server checks every request again.
 */
export type PermissionScope = "all" | "own";

export interface Me {
  id: string;
  email: string;
  name: string;
  /** `is_system` marks the Owner role (it only shapes the UI; the server decides again). */
  roles?: { id: string; name: string; is_system?: boolean }[];
  pending_permissions?: { key: string; scope: PermissionScope; effective_at: string }[];
  permissions: Record<string, PermissionScope>;
  /** Dangerous permissions are suspended until then (after a recovery code or a TOTP reset); null when not. */
  dangerous_suspended_until?: string | null;
  /** The user's own display settings, kept on the server; null = follow the browser (language) or the system (theme). */
  language?: "ar" | "en" | null;
  theme?: "light" | "dark" | null;
  /** The sidebar as this user left it, on every computer; null = never chosen, so open. */
  sidebar?: "open" | "closed" | null;
}

/** The single API slice; feature endpoints are added with injectEndpoints. */
export const api = createApi({
  reducerPath: "api",
  baseQuery,
  tagTypes: ["Me", "Sessions", "Devices", "Roles", "Users", "Permissions", "Clients", "Servers", "Releases", "ReleasePoll", "ReleaseRebuilds", "Alerts", "Inbox", "ReportTokens", "ReportKeys", "Limits", "Status", "Packages", "ChosenPackage", "Signing", "Deployments", "Suspension", "Prepare", "Endpoints", "Prospects", "Pipeline", "Contracts", "FinanceSettings", "FinanceConflicts", "Invoices", "Payments", "FxRates", "Expenses", "ExpenseVendors", "ExpenseCategories", "Onboarding", "BrandEdits", "KhatwaAi", "VideoLibrary", "SiteSettings"],
  endpoints: (build) => ({
    getMe: build.query<Me, void>({
      query: () => "me/",
      providesTags: ["Me"],
      extraOptions: { silent: true },
    }),
  }),
});

export const { useGetMeQuery } = api;
