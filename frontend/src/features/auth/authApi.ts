import { api } from "@/lib/api/api";

/** Where the sign-in flow goes next, as the server says. */
export type NextStage = "mfa_pending" | "enrolment" | "full";

export interface Enrolment {
  /** otpauth:// URI. Shown this once; the server never returns the seed again after confirmation. */
  otpauth_uri: string;
  /** The QR code as rows of "0"/"1", drawn as SVG (no image, no inline HTML). */
  qr: string[];
}

export interface StaffSession {
  id: string;
  created_at: string;
  last_seen_at: string;
  ip: string | null;
  current: boolean;
  /** Signed in on a trusted device: signing it out forgets that device too. */
  trusted_device: boolean;
}

export interface Device {
  id: string;
  label: string;
  created_at: string;
  last_used_at: string;
  expires_at: string;
  current: boolean;
}

/** Auth forms show their own errors and a 401 there is an answer, not a sign-out. */
const FORM = { silent: true, noAuthRedirect: true } as const;

export const authApi = api.injectEndpoints({
  endpoints: (build) => ({
    csrf: build.query<unknown, void>({ query: () => "auth/csrf/", extraOptions: FORM }),
    login: build.mutation<{ next: NextStage }, { email: string; password: string }>({
      query: (body) => ({ url: "auth/login/", method: "POST", body }),
      extraOptions: FORM,
    }),
    verifyTotp: build.mutation<{ next: NextStage }, { code: string; trust_device?: boolean } | { recovery_code: string }>({
      query: (body) => ({ url: "auth/totp/verify/", method: "POST", body }),
      extraOptions: FORM,
    }),
    startEnrolment: build.mutation<Enrolment, void>({
      query: () => ({ url: "auth/totp/enrol/", method: "POST", body: {} }),
      extraOptions: FORM,
    }),
    confirmEnrolment: build.mutation<{ recovery_codes: string[] }, { code: string }>({
      query: (body) => ({ url: "auth/totp/enrol/confirm/", method: "POST", body }),
      extraOptions: FORM,
    }),
    redeemEnrolmentLink: build.mutation<{ next: NextStage }, { token: string; email: string; password: string }>({
      query: (body) => ({ url: "auth/enrolment-link/", method: "POST", body }),
      extraOptions: FORM,
    }),
    acceptInvitation: build.mutation<{ next: NextStage }, { token: string; email: string; new_password: string }>({
      query: (body) => ({ url: "auth/enrolment-link/", method: "POST", body }),
      extraOptions: FORM,
    }),
    requestPasswordReset: build.mutation<unknown, { email: string }>({
      query: (body) => ({ url: "auth/password-reset/", method: "POST", body }),
      extraOptions: FORM,
    }),
    confirmPasswordReset: build.mutation<void, { token: string; new_password: string; code: string }>({
      query: (body) => ({ url: "auth/password-reset/confirm/", method: "POST", body }),
      extraOptions: FORM,
    }),
    logout: build.mutation<void, void>({
      query: () => ({ url: "auth/logout/", method: "POST", body: {} }),
      extraOptions: { noAuthRedirect: true },
    }),
    stepUp: build.mutation<void, { purpose: string; code: string }>({
      query: (body) => ({ url: "auth/step-up/", method: "POST", body }),
      extraOptions: { silent: true },
    }),
    stepUpTest: build.mutation<{ ok: boolean }, void>({
      query: () => ({ url: "auth/step-up/test/", method: "POST", body: {} }),
    }),
    regenerateRecoveryCodes: build.mutation<{ recovery_codes: string[] }, void>({
      query: () => ({ url: "auth/recovery-codes/", method: "POST", body: {} }),
    }),
    sessions: build.query<StaffSession[], void>({ query: () => "auth/sessions/", providesTags: ["Sessions"] }),
    revokeSession: build.mutation<void, string>({
      query: (id) => ({ url: `auth/sessions/${encodeURIComponent(id)}/revoke/`, method: "POST", body: {} }),
      invalidatesTags: ["Sessions", "Devices"], // a session on a trusted device forgets that device too
    }),
    devices: build.query<Device[], void>({
      query: () => "auth/devices/",
      providesTags: ["Devices"],
      extraOptions: { silent: true },
    }),
    revokeDevice: build.mutation<void, string>({
      query: (id) => ({ url: `auth/devices/${encodeURIComponent(id)}/revoke/`, method: "POST", body: {} }),
      invalidatesTags: ["Devices", "Sessions"], // a revoked device's sessions end too
      extraOptions: { silent: true },
    }),
    revokeAllDevices: build.mutation<void, void>({
      query: () => ({ url: "auth/devices/revoke-all/", method: "POST", body: {} }),
      invalidatesTags: ["Devices", "Sessions"],
      extraOptions: { silent: true },
    }),
  }),
});

export const {
  useCsrfQuery,
  useLoginMutation,
  useVerifyTotpMutation,
  useStartEnrolmentMutation,
  useConfirmEnrolmentMutation,
  useRedeemEnrolmentLinkMutation,
  useAcceptInvitationMutation,
  useRequestPasswordResetMutation,
  useConfirmPasswordResetMutation,
  useLogoutMutation,
  useStepUpMutation,
  useStepUpTestMutation,
  useRegenerateRecoveryCodesMutation,
  useSessionsQuery,
  useRevokeSessionMutation,
  useDevicesQuery,
  useRevokeDeviceMutation,
  useRevokeAllDevicesMutation,
} = authApi;

/** A purpose label is a phrase ("Sign a features file"): end it with a full stop before the next sentence. */
export function sentence(text: string): string {
  return /[.!?]$/.test(text) ? text : `${text}.`;
}

/** Labels for the step-up purposes the server knows (accounts.services.STEP_UP_PURPOSES). */
export const STEP_UP_LABELS: Record<string, string> = {
  "step_up.test": "Test the confirmation step",
  "clients.brand_edit": "Send this brand change to the platform",
  "recovery_codes.regenerate": "Replace your recovery codes",
  "users.reset_totp": "Reset another user's authenticator",
  "rbac.dangerous_grant": "Grant a dangerous permission",
  "users.invite": "Invite someone with a dangerous permission",
  "users.reinvite": "Re-invite someone with a dangerous permission",
  "users.deactivate": "Deactivate a staff user",
  "users.cancel_wait": "End another user's waiting period",
  "servers.set_host_key": "Change a server's address or SSH host key",
  "servers.access": "Change who can log in to the servers",
  "servers.secrets": "Issue, rotate or revoke a server's report token",
  "features.manage": "Change a feature package, or the package a client is meant to have",
  "features.sign": "Sign a features file",
  "features.hold_cancel": "Cancel a held features file",
  "features.suspend_approve": "Approve a held suspension now",
  "clients.site_settings": "Change the contact or payment details on a client's site",
  "clients.go_live": "Take a client from UAT to Live",
  "deploy.request": "Request a deployment of a release to a client's servers",
  "deploy.confirm": "Confirm a deployment after its dry-run",
  "deploy.approve": "Approve another person's deployment to a live client",
  "deploy.reconcile": "Re-run a lost or unclear deployment (reconcile)",
  "deploy.first_gated": "Deploy a fresh server for the first time with its features file",
  "clients.domain_manage": "Change a client's domain on the company Cloudflare account",
  "deploy.provision": "Prepare a new server: run the platform's baseline and setup as root, then remove the panel's root key",
  "servers.endpoints": "Point servers at this panel: update their registry host and report addresses",
  "features.deliver": "Deliver a features file to a client's servers",
  "features.mac_rotation": "Move a client from the Mac key to the panel's key",
  "finance.contract": "Record a client's contract, a new contract version or its end",
  "finance.settings": "Change the finance settings",
  "finance.invoice": "Issue, void or adjust an invoice, or issue a credit note",
  "finance.payment": "Record a client's payment or refund, or reverse one",
  "finance.report_resolve": "Choose the right one of two conflicting monthly reports",
  "finance.expenses": "Record or reverse an expense, or change a vendor or a category",
  "finance.partners": "Change a partner or the shares, or record a contribution, loan or repayment",
  "finance.fx": "Enter a month's exchange rate",
  "finance.send": "Email an invoice or a credit note to a client contact",
  "aireviewer.tenant": "Change a client on the AI Speaking Reviewer",
  "aireviewer.key": "Issue or revoke a client's AI Speaking Reviewer key",
  "aireviewer.extra": "Approve or decline a client's extra AI minutes",
  "video.client": "Change a client's video library or video plan",
  "video.rates": "Record what the video service costs, or what we sell it for",
  "releases.accept_rebuild": "Accept a client's rebuilt images for a release",
  "exports.create": "Export a data file",
  "clients.suspend": "Suspend a client, or end a suspension",
  "env_backups.upload": "Upload a client's sealed recovery copy of the server settings",
  "env_backups.download": "Download a client's sealed recovery copy of the server settings",
  "panel.update_request": "Request an update of this panel",
  "panel.update_approve": "Approve another Owner's update of this panel",
  "panel.update_cancel": "Cancel an update of this panel",
  "finance.report_key": "Trust, retire or revoke a server's monthly report key",
  "session.ip_changed": "Your network changed. Confirm it is you before making changes",
};
