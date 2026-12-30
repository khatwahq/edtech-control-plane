import { Link } from "react-router";

import { LISTS_PATH } from "@/components/layout/navigation";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { LIST_GROUPS, type ListId, SETTINGS_LISTS, useOpenLists } from "./lists";

/** Under the Settings tabs, on the page of a list: back to every list, then the lists of its own group. */
export function ListsNav({ list }: { list: ListId }) {
  const tx = useBoardText();
  const group = LIST_GROUPS.find(({ id }) => id === SETTINGS_LISTS.find((item) => item.id === list)!.group)!;
  const lists = useOpenLists(group.id);
  return (
    <nav aria-label={tx("Lists · section")} className="flex flex-wrap items-baseline gap-x-5 gap-y-2 text-[13px]">
      <Link to={LISTS_PATH} className="text-t3 hover:text-t1 hover:underline">{tx("All lists")}</Link>
      <span className="font-medium text-t2">{tx(group.label)}:</span>
      {lists.map((item) => (
        <Link key={item.id} to={item.to} aria-current={item.id === list ? "page" : undefined}
          className={item.id === list ? "font-semibold text-t1" : "text-t3 hover:text-t1 hover:underline"}>{tx(item.label)}</Link>
      ))}
    </nav>
  );
}
