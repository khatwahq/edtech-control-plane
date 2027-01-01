import type { Page } from "@/features/fleet/fleetApi";
import { api } from "@/lib/api/api";
import type { ApiError } from "@/lib/api/errors";

/** One parsed step line of deploy.sh (DeploymentStep): its name, status, exit code and duration. Never its output. */
export interface DeploymentStep {
  phase: "dry_run" | "run";
  seq: number;
  step: string;
  status: string;
  exit_status: number | null;
  duration_ms: number | null;
}

/** One server's deployment inside a job (backend deployments.serializers.DeploymentSerializer). */
export interface Deployment {
  id: string;
  job: string;
  client: string;
  client_name: string;
  /** What the requester types to confirm. */
  client_slug: string;
  server: string;
  server_label: string;
  release: string;
  tag: string;
  kind: "first" | "update" | "reconcile";
  /** The deployment this one reconciles (a reconcile re-run), or null. */
  reconciles: string | null;
  /** The client's stage when it was requested. */
  stage: string;
  state: string;
  requested_by: string;
  requested_by_name: string;
  reason: string;
  /** Set at the confirmation: "not_required", or for a live client "second_person", "single_holder" or "owner_bypass". */
  approval_rule: string;
  /** The second person's email, once they approved. */
  approved_by?: string | null;
  approved_at?: string | null;
  /** The dry-run's hash: an approval names the plan the approver saw. */
  dry_run_digest?: string;
  /** The server itself checked the signed release in the dry-run: a live client is confirmed only then. */
  server_verified?: boolean;
  from_version: string;
  expected_version: string;
  dry_run_at: string | null;
  dry_run_result: string;
  /** The end of the 30 minutes after the dry-run, while it waits for a confirmation or its run; null otherwise. */
  confirm_until: string | null;
  confirmed_at: string | null;
  exit_status: number | null;
  lost: boolean;
  result: string;
  running_version: string;
  refusal: string;
  started_at: string | null;
  finished_at: string | null;
  verify_until: string | null;
  settled_at: string | null;
  pull_access_revoked: boolean | null;
  /** It went ahead with the pre-checks' warning backup_unverified_no_agent (a server without the monitoring agent). */
  backup_unverified_no_agent: boolean;
  /** GAP 11b: the features file this first deploy of a fresh server ships (installed right after it), or null. */
  first_gated_file: string | null;
  created_at: string;
  /** In the one-deployment answer only. */
  steps?: DeploymentStep[];
}

export interface DeployJob {
  id: string;
  client: string;
  release: string;
  tag: string;
  requested_by: string;
  reason: string;
  state: "active" | "done";
  created_at: string;
  deployments: Deployment[];
}

export interface EligibleRelease {
  id: string;
  tag: string;
  published_at: string | null;
}

export interface ClientDeployments {
  results: DeployJob[];
  /** The releases this client may receive (the server's pre-checks of the release and the client). */
  eligible_releases: EligibleRelease[];
  /** The pre-checks' warnings of the client's servers in service, by server id (only those with one): codes of WARNING_TEXT. */
  server_warnings: Record<string, string[]>;
}

/** Every deployment the reader may see, newest first. The summary is over all of them, not over the page. */
export type DeploymentList = Page<Deployment> & { summary: { failed_30_days: number } };

export interface DeployRequest {
  clientId: string;
  release: string;
  servers: string[];
  reason: string;
  /** GAP 11b, an Owner only: the client's signed features file shipped with this first deploy of a fresh server. */
  first_gated_file?: string;
  /** With first_gated_file: the client's slug, typed. */
  confirm?: string;
}

const id = (value: string) => encodeURIComponent(value);
const deploymentPath = (deploymentId: string) => `deployments/${id(deploymentId)}/`;

// The screens show their own errors; the lists refresh only once the server accepted a write.
const write = {
  extraOptions: { silent: true },
  invalidatesTags: (_result: unknown, error: ApiError | undefined) => (error ? [] : ["Deployments" as const]),
};

export const deploymentsApi = api.injectEndpoints({
  endpoints: (build) => ({
    getClientDeployments: build.query<ClientDeployments, string>({
      query: (clientId) => `clients/${id(clientId)}/deployments/`,
      providesTags: ["Deployments"],
    }),
    getDeployments: build.query<DeploymentList, { page: number; page_size: number }>({
      query: (params) => ({ url: "deployments/", params }),
      providesTags: ["Deployments"],
      extraOptions: { silent: true },
    }),
    getDeployment: build.query<Deployment, string>({
      query: deploymentPath,
      providesTags: ["Deployments"],
    }),
    requestDeployment: build.mutation<DeployJob, DeployRequest>({
      query: ({ clientId, ...body }) => ({ url: `clients/${id(clientId)}/deployments/`, method: "POST", body }),
      ...write,
    }),
    confirmDeployment: build.mutation<Deployment, { id: string; confirm: string; /** A live client only: why an Owner deploys alone. */ reason?: string }>({
      query: ({ id: deploymentId, ...body }) => ({ url: `${deploymentPath(deploymentId)}confirm/`, method: "POST", body }),
      ...write,
    }),
    approveDeployment: build.mutation<Deployment, { id: string; confirm: string; dry_run_digest: string }>({
      query: ({ id: deploymentId, ...body }) => ({ url: `${deploymentPath(deploymentId)}approve/`, method: "POST", body }),
      ...write,
    }),
    runDeployment: build.mutation<Deployment, string>({
      query: (deploymentId) => ({ url: `${deploymentPath(deploymentId)}run/`, method: "POST", body: {} }),
      ...write,
    }),
    cancelDeployment: build.mutation<Deployment, string>({
      query: (deploymentId) => ({ url: `${deploymentPath(deploymentId)}cancel/`, method: "POST", body: {} }),
      ...write,
    }),
    reconcileDeployment: build.mutation<Deployment, string>({
      query: (deploymentId) => ({ url: `${deploymentPath(deploymentId)}reconcile/`, method: "POST", body: {} }),
      ...write,
    }),
  }),
});

export const {
  useGetClientDeploymentsQuery,
  useGetDeploymentsQuery,
  useGetDeploymentQuery,
  useRequestDeploymentMutation,
  useConfirmDeploymentMutation,
  useApproveDeploymentMutation,
  useRunDeploymentMutation,
  useCancelDeploymentMutation,
  useReconcileDeploymentMutation,
} = deploymentsApi;
