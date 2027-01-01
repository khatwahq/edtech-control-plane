import { api } from "@/lib/api/api";

/** The lists of Settings, Catalogs (GET /api/catalogs/, hidden entries included). */
export type CatalogList = "providers" | "regions" | "plans" | "os_images" | "currencies";

/** The lists whose entry is masculine in Arabic (a provider, an operating system): their words agree with it. */
export const MASCULINE: ReadonlySet<CatalogList> = new Set(["providers", "os_images"]);

export interface CatalogEntry {
  id: string;
  name: string;
  order: number;
  is_active: boolean;
  is_default: boolean;
  version: number;
  /** How many servers in the fleet use it; null for a currency, which servers do not count. */
  servers: number | null;
  /** Regions and plans only: the provider they belong to. */
  provider?: string;
  /** Plans only. */
  vcpu?: number;
  ram_mb?: number;
  disk_gb?: number;
  /** Plans only, and only for someone with servers.costs: absent otherwise. Both set, or both null. */
  monthly_price_minor?: number | null;
  currency?: string | null;
}

/** `os_images` and `currencies` are absent from a server that does not keep those lists yet. */
export type Catalogs = Record<"providers" | "regions" | "plans", CatalogEntry[]> & Partial<Record<"os_images" | "currencies", CatalogEntry[]>>;

export type CatalogChanges = Partial<Pick<CatalogEntry, "name" | "is_active" | "is_default" | "provider" | "vcpu" | "ram_mb" | "disk_gb" | "monthly_price_minor" | "currency">>;

export const catalogsApi = api.injectEndpoints({
  endpoints: (build) => ({
    getCatalogs: build.query<Catalogs, void>({
      query: () => "catalogs/",
      providesTags: ["Catalogs"],
    }),
    /** The currencies alone, for any signed-in person: whoever records money may hold no server permission. */
    getCurrencies: build.query<CatalogEntry[], void>({
      query: () => "catalogs/currencies/",
      transformResponse: (body: { results: CatalogEntry[] }) => body.results,
      providesTags: ["Catalogs"],
    }),
    addCatalogEntry: build.mutation<CatalogEntry, CatalogChanges & { list: CatalogList }>({
      query: ({ list, ...body }) => ({ url: `catalogs/${list}/`, method: "POST", body }),
      invalidatesTags: ["Catalogs"],
    }),
    // a refused write reloads too: a stale one must show the entry as it is now
    editCatalogEntry: build.mutation<CatalogEntry, CatalogChanges & { list: CatalogList; id: string; version: number }>({
      query: ({ list, id, ...body }) => ({ url: `catalogs/${list}/${encodeURIComponent(id)}/`, method: "PATCH", body }),
      invalidatesTags: ["Catalogs"],
    }),
  }),
});

export const { useGetCatalogsQuery, useGetCurrenciesQuery, useAddCatalogEntryMutation, useEditCatalogEntryMutation } = catalogsApi;
