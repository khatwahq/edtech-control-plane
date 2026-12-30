import { api } from "@/lib/api/api";

export type BrandField =
  | "name_primary"
  | "name_accent"
  | "legal_name"
  | "legal_name_en"
  | "color_primary"
  | "color_secondary"
  | "color_accent"
  | "font_body"
  | "font_display"
  | "phone"
  | "whatsapp"
  | "email"
  | "address"
  | "address_en"
  | "support_url"
  | "facebook"
  | "instagram"
  | "youtube"
  | "tiktok"
  | "meta_title"
  | "meta_description"
  | "admin_title"
  | "lang"
  | "currency_code"
  | "currency_symbol"
  | "jurisdiction"
  | "jurisdiction_en"
  | "effective_date"
  | "team_name"
  | "rights_year";

export type AssetRole = "logo" | "iconmark" | "favicon";

export interface ClientChoice {
  id: string;
  name: string;
  slug: string;
}

export interface OnboardingStep {
  key: string;
  title: string;
  hint: string;
  live: boolean;
  state: "done" | "current" | "next";
  /** false: whether it is done is not known (no check yet, or not for this person). */
  checked?: boolean;
  /** It may be skipped; absent from an older server. */
  optional?: boolean;
  /** Its place among the steps that must be done, out of `steps_total`; null for an optional one; absent from an older server. */
  number?: number | null;
  link: string | null;
}

/** One check of the go-live list (backend onboarding checks): its step, a stable code and where it stands. */
export interface OnboardingCheck {
  step: string;
  code: string;
  status: "ok" | "blocked" | "warn" | "off";
  /** Its step may be skipped, so it never holds the client up; absent from an older server. */
  optional?: boolean;
  /** Its step's number, as the step's own `number`. */
  number?: number | null;
}

export interface OnboardingSummary {
  id: string;
  client: ClientChoice;
  brand_done: boolean;
  steps_done: number;
  steps_total: number;
  /** The step to open: where the person left, or the first one not done; null when nothing known is left. */
  resume_step?: string | null;
  updated_at: string;
  created_at: string;
}

/** One of the client's servers and the company recovery key. */
export interface RecoveryServer {
  server: string;
  label: string;
  /** When Prepare locked it with the key that is set now; null for every other one, so for an "older" one too: not a sign that nothing is locked. */
  sealed_at: string | null;
  /** The key it is locked with: the one set now, or an earlier one of the company. Null when it is not known. Absent from an older panel. */
  sealed_with?: "current" | "older" | null;
  /** When the panel got the server's locked copy; null as long as it has none, which is no fault. */
  stored_at: string | null;
  /** planned or provisioned: Prepare can still run on it; ready or maintenance: it cannot. Absent from an older server. */
  status?: string;
}

export interface OnboardingDetail extends OnboardingSummary {
  version: number;
  steps: OnboardingStep[];
  brand: Record<BrandField, string>;
  problems: Partial<Record<string, string[]>>;
  labels: Record<string, string>;
  assets: Record<AssetRole, { present: boolean; size: number; suffix: string }>;
  brand_request: { enabled: boolean; reason: string };
  /** The company recovery key's public side, one for every client; null when none is set. Absent from an older server. */
  recovery_key?: { fingerprint: string } | null;
  /** Something is set as the key, and it cannot be used (recovery_key is null then): not the same as "not set". Absent from an older panel. */
  recovery_key_invalid?: boolean;
  /**
   * Empty says nothing about the servers: also for someone who may not see them, and while no key is set. Absent from an
   * older server.
   */
  recovery_servers?: RecoveryServer[];
  /** The surfaces the preview draws on, as the contrast check uses them. */
  preview: { light_surface: string; dark_surface: string; header_text: string };
}

function onboardingPath(id: string): string {
  return `onboarding/${encodeURIComponent(id)}/`;
}

function assetPath(id: string, role: AssetRole): string {
  return `${onboardingPath(id)}assets/${role}/`;
}

export function assetUrl(id: string, role: AssetRole): string {
  return `/api/${assetPath(id, role)}`;
}

export function brandZipUrl(id: string): string {
  return `/api/${onboardingPath(id)}brand.zip`;
}

const onboardingApi = api.injectEndpoints({
  endpoints: (build) => ({
    getOnboardings: build.query<{ results: OnboardingSummary[] }, void>({
      query: () => "onboarding/",
      providesTags: ["Onboarding"],
    }),
    getOnboardingClients: build.query<{ results: ClientChoice[] }, void>({
      query: () => "onboarding/clients/",
      providesTags: ["Onboarding"],
    }),
    getOnboardingChecks: build.query<{ results: OnboardingCheck[] }, string>({
      query: (id) => `${onboardingPath(id)}checks/`,
      providesTags: ["Onboarding"],
    }),
    getOnboarding: build.query<OnboardingDetail, string>({
      query: onboardingPath,
      providesTags: ["Onboarding"],
    }),
    // where the person left the wizard, for the next visit; it says nothing about what is done
    keepStep: build.mutation<OnboardingDetail, { id: string; step: string; version: number }>({
      query: ({ id, ...body }) => ({ url: `${onboardingPath(id)}step/`, method: "PUT", body }),
      invalidatesTags: ["Onboarding"],
      extraOptions: { silent: true },
    }),
    startOnboarding: build.mutation<OnboardingDetail, { client: string }>({
      query: (body) => ({ url: "onboarding/", method: "POST", body }),
      invalidatesTags: ["Onboarding"],
    }),
    saveBrand: build.mutation<OnboardingDetail, { id: string; version: number; values: Partial<Record<BrandField, string>> }>({
      query: ({ id, version, values }) => ({
        url: `${onboardingPath(id)}brand/`,
        method: "PUT",
        body: { version, values },
      }),
      invalidatesTags: ["Onboarding"],
      extraOptions: { silent: true },
    }),
    finishBrand: build.mutation<OnboardingDetail, { id: string; version: number }>({
      query: ({ id, version }) => ({
        url: `${onboardingPath(id)}brand/finish/`,
        method: "POST",
        body: { version },
      }),
      invalidatesTags: ["Onboarding"],
      extraOptions: { silent: true },
    }),
    uploadAsset: build.mutation<OnboardingDetail, { id: string; role: AssetRole; file: File; version: number }>({
      query: ({ id, role, file, version }) => {
        const body = new FormData();
        body.append("file", file);
        return { url: `${assetPath(id, role)}?version=${version}`, method: "POST", body };
      },
      invalidatesTags: ["Onboarding"],
      extraOptions: { silent: true },
    }),
    removeAsset: build.mutation<OnboardingDetail, { id: string; role: AssetRole; version: number }>({
      query: ({ id, role, version }) => ({ url: `${assetPath(id, role)}?version=${version}`, method: "DELETE" }),
      invalidatesTags: ["Onboarding"],
      extraOptions: { silent: true },
    }),
  }),
});

export const {
  useGetOnboardingsQuery,
  useGetOnboardingClientsQuery,
  useGetOnboardingQuery,
  useGetOnboardingChecksQuery,
  useKeepStepMutation,
  useStartOnboardingMutation,
  useSaveBrandMutation,
  useFinishBrandMutation,
  useUploadAssetMutation,
  useRemoveAssetMutation,
} = onboardingApi;
