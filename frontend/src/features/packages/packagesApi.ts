import { api } from "@/lib/api/api";

/** One key of the panel's copy of the platform's feature catalog (backend features/catalog.py). */
export interface CatalogFeature {
  key: string;
  /** A key of `Catalog.groups`: the heading the editor shows it under. */
  group?: string;
  label: string;
  description: string;
  requires: string[];
  released: boolean;
  control: boolean;
  core: boolean;
  gated_since: string;
  /** A released product feature: a package or a custom set may name it (never a control switch). */
  choosable: boolean;
}

export interface Catalog {
  platform_source: string;
  platform_commit: string;
  /** The headings of the editor, in its order. */
  groups?: { key: string; label: string; label_ar: string }[];
  features: CatalogFeature[];
}

export interface OutdatedClient {
  client: string;
  name: string;
  slug: string;
  status: string;
  package_version: number;
  chosen_at: string;
  /** The version of the client's choice: what a re-apply names. */
  version: number;
}

export interface Package {
  id: string;
  name: string;
  description: string;
  features: string[];
  archived: boolean;
  archived_at: string | null;
  version: number;
  updated_at: string;
  /** How many clients are meant to have this package, and how many of them chose an older version of it. */
  clients: number;
  outdated: number;
  /** In the detail answer only: the clients on an older version (listed only to a holder who also reads clients). */
  clients_visible?: boolean;
  outdated_clients?: OutdatedClient[];
}

/** What a client is MEANT to have: never the set its server runs (that is its confirmed file, signerApi). */
export interface ChosenPackage {
  package: { id: string; name: string; version: number; archived: boolean } | null;
  package_version: number | null;
  custom: boolean;
  outdated: boolean;
  /** The set is exactly the package's current set (only then is the package's name shown alone next to it). */
  matches_package: boolean;
  features: string[];
  reason: string;
  chosen_at: string;
}

export interface ClientPackage {
  client: string;
  /** The choice's version: 0 before the first choice. */
  version: number;
  chosen_package: ChosenPackage | null;
  delivered: false;
  note: string;
}

export type PackageScope = "false" | "true";

const packagePath = (id: string) => `features/packages/${encodeURIComponent(id)}/`;
const clientPath = (id: string) => `clients/${encodeURIComponent(id)}/package/`;

export const packagesApi = api.injectEndpoints({
  endpoints: (build) => ({
    getCatalog: build.query<Catalog, void>({
      query: () => "features/catalog/",
    }),
    getPackages: build.query<{ results: Package[] }, PackageScope>({
      query: (archived) => ({ url: "features/packages/", params: { archived } }),
      providesTags: ["Packages"],
    }),
    getPackage: build.query<Package, string>({
      query: (id) => packagePath(id),
      providesTags: ["Packages"],
    }),
    // Every write answers 403 step_up_required first: the base query asks for a fresh code and sends it once more.
    createPackage: build.mutation<Package, { name: string; description: string; features: string[] }>({
      query: (body) => ({ url: "features/packages/", method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (error ? [] : ["Packages"]),
    }),
    editPackage: build.mutation<Package, { id: string; version: number; name?: string; description?: string; features?: string[] }>({
      query: ({ id, ...body }) => ({ url: packagePath(id), method: "PATCH", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (error && (error as { code?: string }).code !== "stale_version" ? [] : ["Packages", "ChosenPackage"]),
    }),
    archivePackage: build.mutation<Package, { id: string; version: number; restore?: boolean }>({
      query: ({ id, version, restore }) => ({ url: `${packagePath(id)}${restore ? "restore" : "archive"}/`, method: "POST", body: { version } }),
      extraOptions: { silent: true },
      invalidatesTags: ["Packages"],
    }),
    getClientPackage: build.query<ClientPackage, string>({
      query: (clientId) => clientPath(clientId),
      providesTags: ["ChosenPackage"],
    }),
    choosePackage: build.mutation<ClientPackage, { clientId: string; version: number; reason: string; package?: string; features?: string[] }>({
      query: ({ clientId, ...body }) => ({ url: clientPath(clientId), method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: ["ChosenPackage", "Packages"],
    }),
    reapplyPackage: build.mutation<ClientPackage, { clientId: string; version: number; reason: string }>({
      query: ({ clientId, ...body }) => ({ url: `${clientPath(clientId)}reapply/`, method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: ["ChosenPackage", "Packages"],
    }),
  }),
});

export const {
  useGetCatalogQuery,
  useGetPackagesQuery,
  useGetPackageQuery,
  useCreatePackageMutation,
  useEditPackageMutation,
  useArchivePackageMutation,
  useGetClientPackageQuery,
  useChoosePackageMutation,
  useReapplyPackageMutation,
} = packagesApi;
