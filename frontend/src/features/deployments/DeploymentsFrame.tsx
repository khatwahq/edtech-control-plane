import type { ReactNode } from "react";
import { Link } from "react-router";

import { clientReaders, deployReaders, releaseReaders } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

const TABS = [
  { id: "deployments", label: "Deployments", to: "/deployments", readers: [deployReaders, clientReaders] },
  { id: "releases", label: "Releases", to: "/releases", readers: [releaseReaders] },
] as const;

/** The frame of the two pages (Screens 23 and 35): the title with its button, then the tabs this person may open. */
export function DeploymentsFrame({ current, count, action, children }: { current: (typeof TABS)[number]["id"]; count?: number; action?: ReactNode; children: ReactNode }) {
  const tx = useBoardText();
  const me = useMe();
  return (
    <div className="flex min-w-0 flex-col gap-6 [line-height:normal]">
      <div className="flex flex-wrap items-center gap-3.5">
        <h1 className="m-0 text-[28px] font-semibold leading-[1.3] text-t1 en:tracking-[-0.03em] ar:text-[26px]">{tx(TABS.find((tab) => tab.id === current)!.label)}</h1>
        {count !== undefined && <span dir="ltr" className="font-mono text-[14px] tabular-nums text-t3">{count}</span>}
        {action && <span className="ms-auto">{action}</span>}
      </div>
      <nav aria-label={tx("Deployments and releases · section")} className="flex border-b border-line">
        {TABS.filter((tab) => tab.readers.every((keys) => keys.some((key) => hasPermission(me, key)))).map((tab) => (
          <Link key={tab.id} to={tab.to} aria-current={tab.id === current ? "page" : undefined}
            className={cn("-mb-px me-[22px] inline-flex h-10 items-center border-b-2 text-[13.5px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ar:text-[14px]", tab.id === current ? "border-primary font-semibold text-t1" : "border-transparent font-medium text-t3 hover:text-t1")}>
            {tx(tab.label)}
          </Link>
        ))}
      </nav>
      {children}
    </div>
  );
}
