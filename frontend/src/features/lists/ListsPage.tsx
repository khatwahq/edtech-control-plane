import { ChevronRight } from "lucide-react";
import { Link } from "react-router";

import { SettingsFrame } from "@/components/crm/SettingsFrame";
import { LISTS_PATH } from "@/components/layout/navigation";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { LIST_GROUPS, useOpenLists } from "./lists";

/** Settings, Lists: every list the forms choose from, by where it is used. Each opens its own page. */
export function ListsPage() {
  const tx = useBoardText();
  const lists = useOpenLists();
  const groups = LIST_GROUPS.map((group) => ({ ...group, lists: lists.filter((list) => list.group === group.id) })).filter((group) => group.lists.length);
  return (
    <SettingsFrame at={LISTS_PATH} title={tx("Lists · section")} sub={tx("What the forms offer you to choose from. Add to a list here, and it shows in its forms.")}>
      <div className="grid items-start gap-5 min-[1000px]:grid-cols-3">
        {groups.map((group) => (
          <section key={group.id} aria-labelledby={`lists-${group.id}`} className="min-w-0 rounded-[14px] border border-line">
            <h2 id={`lists-${group.id}`} className="m-0 border-b border-line px-[18px] py-3.5 text-[15px] font-semibold text-t1">{tx(group.label)}</h2>
            <ul className="m-0 flex list-none flex-col p-1.5">
              {group.lists.map((list) => (
                <li key={list.id}>
                  <Link to={list.to} className="flex items-center gap-3 rounded-[10px] px-3 py-2.5 hover:bg-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                    <span className="flex min-w-0 flex-col gap-0.5">
                      <span className="text-[13.5px] font-medium text-t1 ar:text-[14px]">{tx(list.label)}</span>
                      <span className="text-[12.5px] leading-[1.6] text-t3">{tx(list.used)}</span>
                    </span>
                    <ChevronRight aria-hidden="true" strokeWidth={1.75} className="ms-auto size-4 flex-none text-t3 rtl:rotate-180" />
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </SettingsFrame>
  );
}
