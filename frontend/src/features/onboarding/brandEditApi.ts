import { api } from "@/lib/api/api";

import type { AssetRole, BrandField, OnboardingDetail } from "./onboardingApi";

/** A client's brand edit (W-2), as the API answers (backend onboarding/brand_edit_views.py). */
export type BrandEditState = "reading" | "draft" | "queued" | "pushing" | "waiting" | "merged" | "needs_person" | "refused" | "cancelled";

export interface BrandEditSwitch {
  enabled: boolean;
  reason: string;
}

export interface BrandEditSummary {
  id: string;
  client: { id: string; name: string; slug: string };
  state: BrandEditState;
  state_label: string;
  version: number;
  pr: { number: number; url: string } | null;
  reason_code: string;
  reason: string;
  merge_sha: string;
  created_at: string;
  updated_at: string;
  finished_at: string | null;
}

export interface BrandEditDetail extends BrandEditSummary {
  switch: BrandEditSwitch;
  brand: Record<BrandField, string>;
  before: Record<BrandField, string>;
  problems: Partial<Record<string, string[]>>;
  labels: Record<string, string>;
  assets: Record<AssetRole, { before: { present: boolean; suffix: string }; after: { present: boolean; suffix: string } }>;
  preview: OnboardingDetail["preview"];
  previewed: boolean;
  diff: { field: BrandField; label: string; before: string; after: string }[];
  replaced: AssetRole[];
  files: { path: string; change: "added" | "changed" | "removed" }[];
  refusal: { code: string; message: string } | null;
  base_sha: string;
  branch: string;
  status_seen: string;
  confirmed_by: string;
  confirmed_at: string | null;
  wait_until: string | null;
}

/** The states the bot is still working on: the page asks again every few seconds while one lasts. */
export const WORKING: BrandEditState[] = ["reading", "queued", "pushing", "waiting"];

const editPath = (id: string) => `brand-edits/${encodeURIComponent(id)}/`;

export function brandEditAssetUrl(id: string, role: AssetRole, side: "before" | "after", bust = 0): string {
  return `/api/${editPath(id)}assets/${role}/?side=${side}&v=${bust}`;
}

/** The client's brand page (W-2), reached from the client's sheet. */
export function clientBrandPath(clientId: string): string {
  return `/clients/${encodeURIComponent(clientId)}/brand`;
}

const brandEditApi = api.injectEndpoints({
  endpoints: (build) => ({
    getBrandEdits: build.query<{ switch: BrandEditSwitch; results: BrandEditSummary[] }, string>({
      query: (client) => `brand-edits/?client=${encodeURIComponent(client)}`,
      providesTags: ["BrandEdits"],
    }),
    getBrandEdit: build.query<BrandEditDetail, string>({
      query: editPath,
      providesTags: ["BrandEdits"],
    }),
    startBrandEdit: build.mutation<BrandEditDetail, { client: string }>({
      query: (body) => ({ url: "brand-edits/", method: "POST", body }),
      invalidatesTags: ["BrandEdits"],
      extraOptions: { silent: true },
    }),
    saveBrandEdit: build.mutation<BrandEditDetail, { id: string; version: number; values: Partial<Record<BrandField, string>> }>({
      query: ({ id, version, values }) => ({ url: `${editPath(id)}brand/`, method: "PUT", body: { version, values } }),
      invalidatesTags: ["BrandEdits"],
      extraOptions: { silent: true },
    }),
    replaceBrandEditAsset: build.mutation<BrandEditDetail, { id: string; role: AssetRole; file: File; version: number }>({
      query: ({ id, role, file, version }) => {
        const body = new FormData();
        body.append("file", file);
        return { url: `${editPath(id)}assets/${role}/?version=${version}`, method: "POST", body };
      },
      invalidatesTags: ["BrandEdits"],
      extraOptions: { silent: true },
    }),
    keepBrandEditAsset: build.mutation<BrandEditDetail, { id: string; role: AssetRole; version: number }>({
      query: ({ id, role, version }) => ({ url: `${editPath(id)}assets/${role}/?version=${version}`, method: "DELETE" }),
      invalidatesTags: ["BrandEdits"],
      extraOptions: { silent: true },
    }),
    previewBrandEdit: build.mutation<BrandEditDetail, { id: string; version: number }>({
      query: ({ id, version }) => ({ url: `${editPath(id)}preview/`, method: "POST", body: { version } }),
      invalidatesTags: ["BrandEdits"],
      extraOptions: { silent: true },
    }),
    confirmBrandEdit: build.mutation<BrandEditDetail, { id: string; version: number }>({
      query: ({ id, version }) => ({ url: `${editPath(id)}confirm/`, method: "POST", body: { version } }),
      invalidatesTags: ["BrandEdits"],
      extraOptions: { silent: true },
    }),
    cancelBrandEdit: build.mutation<BrandEditDetail, { id: string; version: number }>({
      query: ({ id, version }) => ({ url: `${editPath(id)}cancel/`, method: "POST", body: { version } }),
      invalidatesTags: ["BrandEdits"],
      extraOptions: { silent: true },
    }),
  }),
});

export const {
  useGetBrandEditsQuery,
  useGetBrandEditQuery,
  useStartBrandEditMutation,
  useSaveBrandEditMutation,
  useReplaceBrandEditAssetMutation,
  useKeepBrandEditAssetMutation,
  usePreviewBrandEditMutation,
  useConfirmBrandEditMutation,
  useCancelBrandEditMutation,
} = brandEditApi;
