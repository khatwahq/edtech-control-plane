import { api } from "@/lib/api/api";

import type { ClientPackage } from "./packagesApi";

/** A signing request (backend features.serializers.SigningRequestSerializer). Never a file's bytes or a seal. */
export type RequestKind = "sign" | "renewal" | "rotation" | "suspend" | "unsuspend";
export type RequestState = "pending" | "held" | "signed" | "refused" | "cancelled";

export interface SigningRequest {
  id: string;
  client: string;
  kind: RequestKind;
  /** The set asked for (catalog keys). */
  features: string[];
  package: string | null;
  package_version: number | null;
  reason: string;
  /** The requester's email; null for the system's renewals. */
  requested_by: string | null;
  state: RequestState;
  risky: boolean | null;
  hold_started_at: string | null;
  /** While held: when the hold ends (the signer signs at its next sweep after it). */
  hold_ends_at: string | null;
  /** What a held (or once held) request removes, as the signer told the Owners; null when never held. */
  removed: string[] | null;
  /** The signer's refusal code (features.signer.Refusal); empty unless refused. */
  refusal: string;
  decided_at: string | null;
  created_at: string;
}

export type FileState = "signed" | "delivered" | "confirmed" | "superseded" | "failed";

/** A signed features file, described only (backend FeatureFileSerializer): never its bytes (decision 22). */
export interface FeatureFile {
  id: string;
  client: string;
  version: number;
  issued_at: string;
  expires_at: string;
  enabled: string[];
  package: string | null;
  package_name: string | null;
  package_version: number | null;
  request: string;
  sha256: string;
  state: FileState;
  signer_fingerprint: string;
  created_at: string;
}

const signerPath = (clientId: string, rest: string) => `clients/${encodeURIComponent(clientId)}/features/${rest}/`;

export const signerApi = api.injectEndpoints({
  endpoints: (build) => ({
    /** The chosen set a signing would sign now, and the version the request names (features.sign). */
    getSignable: build.query<ClientPackage, string>({
      query: (clientId) => signerPath(clientId, "sign"),
      providesTags: ["ChosenPackage"],
    }),
    getSigningRequests: build.query<{ results: SigningRequest[] }, string>({
      query: (clientId) => signerPath(clientId, "requests"),
      providesTags: ["Signing"],
    }),
    getFeatureFiles: build.query<{ results: FeatureFile[] }, string>({
      query: (clientId) => signerPath(clientId, "files"),
      providesTags: ["Signing"],
    }),
    // 403 step_up_required first (purpose features.sign): the base query asks for a fresh code and sends it once more.
    signFeatures: build.mutation<SigningRequest, { clientId: string; version: number; reason: string }>({
      query: ({ clientId, ...body }) => ({ url: signerPath(clientId, "sign"), method: "POST", body }),
      extraOptions: { silent: true },
      // a stale version reloads the chosen set, so the dialog shows what would be signed now
      invalidatesTags: (_result, error) => (!error ? ["Signing"] : (error as { code?: string }).code === "stale_version" ? ["ChosenPackage"] : []),
    }),
    // Owner only, with a step-up (purpose features.hold_cancel).
    cancelSigningRequest: build.mutation<SigningRequest, string>({
      query: (id) => ({ url: `features/requests/${encodeURIComponent(id)}/cancel/`, method: "POST", body: {} }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (!error || (error as { code?: string }).code === "not_cancellable" ? ["Signing"] : []),
    }),
  }),
});

export const {
  useGetSignableQuery,
  useGetSigningRequestsQuery,
  useGetFeatureFilesQuery,
  useSignFeaturesMutation,
  useCancelSigningRequestMutation,
} = signerApi;
