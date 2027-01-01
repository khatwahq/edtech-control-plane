import { api } from "@/lib/api/api";

import type { ClientPackage } from "./packagesApi";

/** A signing request (backend features.serializers.SigningRequestSerializer). Never a file's bytes or a seal. */
export type RequestKind = "sign" | "renewal" | "rotation" | "suspend" | "unsuspend" | "mac_rotation";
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
  /** A held suspend approved now by a second Owner (their email, and when), while that approval stands. */
  approved_by: string | null;
  approved_at: string | null;
  /** The signer's refusal code (features.signer.Refusal); empty unless refused. */
  refusal: string;
  decided_at: string | null;
  created_at: string;
}

/**
 * After its hold, the panel signs a request and sends its file by itself (backend deployments/delivery.py, _auto_files):
 * a removal, a suspension or its end, and a move from the Mac key. Not a rotation of the panel's own key: its file is
 * never sent that way.
 */
export const sentByItself = (row: SigningRequest) => row.kind !== "rotation";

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
  /** A key rotation's paired file: the Deliver button never sends it (a rotation's delivery is not built). */
  rotation: boolean;
  /** GAP 7: the Mac rotation this file goes with (Deliver sends both, as features rotate; Owner only), or null. */
  mac_rotation: string | null;
  /** Whether the signed payload carries the client's support WhatsApp link: yes or no, never the link itself. */
  support_link_included: boolean;
  created_at: string;
}

/** A features delivery (backend deployments.serializers.DeliverySerializer): never the file, stdin or output. */
export type DeliveryState = "queued" | "running" | "confirmed" | "refused" | "unknown" | "failed";
/** GAP 7: an uploaded Mac rotation (backend MacRotationSerializer). Never its bytes. */
export type MacRotationState = "held" | "signed" | "delivered" | "confirmed" | "partial" | "failed" | "refused" | "cancelled";

export interface MacRotation {
  id: string;
  client: string;
  request: string;
  /** The paired file, once the signer signed it. */
  file: string | null;
  uploaded_by: string | null;
  old_fingerprint: string;
  new_fingerprint: string;
  issued_at: string;
  expires_at: string;
  sha256: string;
  state: MacRotationState;
  confirmed_at: string | null;
  created_at: string;
}

/** What an uploaded rotation says, and the set its paired file turns on (nothing stored). */
export interface MacRotationCheck {
  old_fingerprint: string;
  new_fingerprint: string;
  issued_at: string;
  expires_at: string;
  sha256: string;
  features: string[];
  hold_minutes: number;
}

export type DeliveryTrigger = "manual" | "renewal" | "renewal_retry" | "hold_release" | "suspension_retry" | "first_deploy";

export interface Delivery {
  id: string;
  file: string;
  server: string;
  server_label: string;
  trigger: DeliveryTrigger;
  requested_by: string | null;
  state: DeliveryState;
  /** A stable code (refusals.ts DELIVERY_TEXT). */
  result: string;
  /** The installer's own refusal reason, as it sent it (checked: lower-case letters, digits, underscores). */
  installer_reason: string;
  reported_status: string;
  reported_version: number | null;
  confirmed_via: "" | "installer" | "report";
  exit_status: number | null;
  lost: boolean;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

/** What a server reports of its own features file (its agent's report); null when it reports none (today). */
export interface ReportedFeatures {
  version: number;
  valid: boolean;
  expires_at: string | null;
  days_left: number | null;
  suspended: boolean | null;
}

export interface DeliveryServer {
  id: string;
  label: string;
  status: string;
  reported: ReportedFeatures | null;
  /** GAP 7: still trusts only the Mac key after a partly confirmed move: only a new Mac rotation goes to it. */
  on_mac_key?: boolean;
}

export interface Deliveries {
  servers: DeliveryServer[];
  /** The client's newest confirmed file and its days left; null when no file is confirmed yet. */
  confirmed: { file: string; version: number; expires_at: string; days_left: number } | null;
  results: Delivery[];
}

const signerPath = (clientId: string, rest: string) => `clients/${encodeURIComponent(clientId)}/features/${rest}/`;

/** The client's "Powered by Khatwa" switch and the client version a change names. */
export interface PoweredBy {
  client: string;
  powered_by_khatwa: boolean;
  version: number;
}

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
    getDeliveries: build.query<Deliveries, string>({
      query: (clientId) => signerPath(clientId, "deliveries"),
      providesTags: ["Signing"],
    }),
    // features.sign, with a step-up (purpose features.deliver): the base query asks for a fresh code and sends it again.
    deliverFile: build.mutation<{ results: Delivery[] }, string>({
      query: (fileId) => ({ url: `features/files/${encodeURIComponent(fileId)}/deliver/`, method: "POST", body: {} }),
      extraOptions: { silent: true },
      invalidatesTags: ["Signing"],
    }),
    // 403 step_up_required first (purpose features.sign): the base query asks for a fresh code and sends it once more.
    signFeatures: build.mutation<SigningRequest, { clientId: string; version: number; reason: string }>({
      query: ({ clientId, ...body }) => ({ url: signerPath(clientId, "sign"), method: "POST", body }),
      extraOptions: { silent: true },
      // a stale version reloads the chosen set, so the dialog shows what would be signed now
      invalidatesTags: (_result, error) => (!error ? ["Signing"] : (error as { code?: string }).code === "stale_version" ? ["ChosenPackage"] : []),
    }),
    getPoweredBy: build.query<PoweredBy, string>({
      query: (clientId) => signerPath(clientId, "powered-by"),
      providesTags: ["Signing"],
    }),
    // features.sign and a step-up (purpose features.sign): the base query asks for a fresh code and sends it once more.
    setPoweredBy: build.mutation<PoweredBy, { clientId: string; shown: boolean; reason: string; version: number }>({
      query: ({ clientId, shown, reason, version }) => ({ url: signerPath(clientId, "powered-by"), method: "POST", body: { powered_by_khatwa: shown, reason, version } }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (!error ? ["Signing", "Clients"] : (error as { code?: string }).code === "stale_version" ? ["Signing", "Clients"] : []),
    }),
    getMacRotations: build.query<{ results: MacRotation[] }, string>({
      query: (clientId) => signerPath(clientId, "mac-rotation"),
      providesTags: ["Signing"],
    }),
    // GAP 7: Owner with features.sign. Verifies the upload and says what it does; stores nothing.
    checkMacRotation: build.mutation<MacRotationCheck, { clientId: string; rotation: string }>({
      query: ({ clientId, rotation }) => ({ url: signerPath(clientId, "mac-rotation/check"), method: "POST", body: { rotation } }),
      extraOptions: { silent: true },
    }),
    // 403 step_up_required first (purpose features.mac_rotation): the base query asks for a fresh code and sends it once more.
    requestMacRotation: build.mutation<MacRotation, { clientId: string; rotation: string; reason: string }>({
      query: ({ clientId, ...body }) => ({ url: signerPath(clientId, "mac-rotation"), method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (!error ? ["Signing"] : []),
    }),
    // Owner only, with a step-up (purpose features.hold_cancel).
    cancelSigningRequest: build.mutation<SigningRequest, string>({
      query: (id) => ({ url: `features/requests/${encodeURIComponent(id)}/cancel/`, method: "POST", body: {} }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (!error || (error as { code?: string }).code === "not_cancellable" ? ["Signing", "Suspension"] : []),
    }),
  }),
});

export const {
  useGetSignableQuery,
  useGetPoweredByQuery,
  useSetPoweredByMutation,
  useGetSigningRequestsQuery,
  useGetFeatureFilesQuery,
  useGetDeliveriesQuery,
  useDeliverFileMutation,
  useSignFeaturesMutation,
  useCancelSigningRequestMutation,
  useGetMacRotationsQuery,
  useCheckMacRotationMutation,
  useRequestMacRotationMutation,
} = signerApi;
