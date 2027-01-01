import {
  EXPENSE_CATEGORIES_PATH, SERVER_LISTS_PATH, VENDORS_PATH, expenseReaders, packageManagers, pipelineReaders, serverListManagers,
} from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useGetCurrenciesQuery, useGetCatalogsQuery } from "@/features/catalogs/catalogsApi";

export type ListId = "providers" | "plans" | "regions" | "os_images" | "currencies" | "categories" | "vendors" | "packages" | "stages" | "lost_reasons" | "sources";
export type ListGroup = "servers" | "finance" | "sales";

export interface SettingsList {
  id: ListId;
  group: ListGroup;
  label: string;
  /** Where its entries are offered. */
  used: string;
  to: string;
  /** Any one of these opens its page, as the router asks. */
  readers: string[];
  /** What reads it: read again when the person comes back from the list to a form. */
  tag: "Catalogs" | "ExpenseCategories" | "ExpenseVendors" | "Packages" | "Pipeline";
}

export const LIST_GROUPS: { id: ListGroup; label: string }[] = [
  { id: "servers", label: "Servers" },
  { id: "finance", label: "Finance" },
  { id: "sales", label: "Sales" },
];

/** Every list the forms choose from, where it is managed. Settings, Lists shows them, and each select links to its own. */
export const SETTINGS_LISTS: SettingsList[] = [
  { id: "providers", group: "servers", label: "Providers · section", used: "The companies the servers are rented from.", to: `${SERVER_LISTS_PATH}?list=providers`, readers: serverListManagers, tag: "Catalogs" },
  { id: "plans", group: "servers", label: "Server plans", used: "The sizes a provider rents out, and what each costs.", to: `${SERVER_LISTS_PATH}?list=plans`, readers: serverListManagers, tag: "Catalogs" },
  { id: "regions", group: "servers", label: "Regions · section", used: "Where a server is.", to: `${SERVER_LISTS_PATH}?list=regions`, readers: serverListManagers, tag: "Catalogs" },
  { id: "os_images", group: "servers", label: "OS images · section", used: "What a new server runs.", to: `${SERVER_LISTS_PATH}?list=os_images`, readers: serverListManagers, tag: "Catalogs" },
  { id: "currencies", group: "finance", label: "Currencies · section", used: "Offered in every form with money.", to: `${SERVER_LISTS_PATH}?list=currencies`, readers: serverListManagers, tag: "Catalogs" },
  { id: "categories", group: "finance", label: "Expense categories · section", used: "What an expense was for.", to: EXPENSE_CATEGORIES_PATH, readers: expenseReaders, tag: "ExpenseCategories" },
  { id: "vendors", group: "finance", label: "Vendors · section", used: "Who we pay, and when each payment is due.", to: VENDORS_PATH, readers: expenseReaders, tag: "ExpenseVendors" },
  { id: "packages", group: "sales", label: "Packages", used: "The features a client gets with each package.", to: "/packages", readers: packageManagers, tag: "Packages" },
  { id: "stages", group: "sales", label: "Sales stages", used: "The steps a lead moves through.", to: "/pipeline", readers: pipelineReaders, tag: "Pipeline" },
  { id: "lost_reasons", group: "sales", label: "Lost reasons · section", used: "Why a lead did not become a client.", to: "/pipeline?tab=lost-reasons", readers: pipelineReaders, tag: "Pipeline" },
  { id: "sources", group: "sales", label: "Lead sources", used: "Where a lead came from.", to: "/pipeline?tab=sources", readers: pipelineReaders, tag: "Pipeline" },
];

/**
 * The lists this person may open. The operating systems and the currencies are left out until the server says it keeps
 * them (an older one does not), so no link leads to a list that is not there.
 */
export function useOpenLists(group?: ListGroup): SettingsList[] {
  const me = useMe();
  const mine = SETTINGS_LISTS.filter((list) => (!group || list.group === group) && list.readers.some((key) => hasPermission(me, key)));
  const kept = useGetCatalogsQuery(undefined, { skip: !mine.some(({ id }) => id === "os_images" || id === "currencies") }).currentData;
  return mine.filter(({ id }) => (id !== "os_images" && id !== "currencies") || kept?.[id]);
}

/** One list, when this person may open it. */
export function useOpenList(id: ListId): SettingsList | undefined {
  const me = useMe();
  const list = SETTINGS_LISTS.find((item) => item.id === id)!;
  const allowed = list.readers.some((key) => hasPermission(me, key));
  // the same request the money forms already make
  const currencies = useGetCurrenciesQuery(undefined, { skip: !allowed || id !== "currencies" }).currentData;
  return allowed && (id !== "currencies" || currencies) ? list : undefined;
}
