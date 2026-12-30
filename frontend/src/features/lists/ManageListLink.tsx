import { useEffect, useState } from "react";
import { useDispatch } from "react-redux";
import { Link } from "react-router";

import { api } from "@/lib/api/api";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { type ListId, useOpenList } from "./lists";

/**
 * "Manage this list", beside a select whose choices are kept in Settings, for someone who may open that list. It opens in a
 * new tab, so the form keeps what was typed; when the person comes back, the choices are read again.
 */
export function ManageListLink({ list, className }: { list: ListId; className?: string }) {
  const tx = useBoardText();
  const dispatch = useDispatch();
  const open = useOpenList(list);
  const [visited, setVisited] = useState(false);
  const tag = open?.tag;
  useEffect(() => {
    if (!visited || !tag) return;
    const again = () => {
      // a changed package can also leave a client on its older version
      dispatch(api.util.invalidateTags(tag === "Packages" ? [tag, "ChosenPackage"] : [tag]));
    };
    window.addEventListener("focus", again);
    return () => window.removeEventListener("focus", again);
  }, [visited, tag, dispatch]);
  return open ? (
    <Link to={open.to} target="_blank" onClick={() => setVisited(true)}
      className={cn("flex-none whitespace-nowrap text-[12px] font-normal leading-normal text-t3 underline underline-offset-2 hover:text-t1", className)}>
      {tx("Manage this list")}<span className="sr-only">: {tx(open.label)}</span>
    </Link>
  ) : null;
}
