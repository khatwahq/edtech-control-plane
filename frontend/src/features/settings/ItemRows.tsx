import { Pencil } from "lucide-react";
import { type ComponentPropsWithRef, type ReactNode, useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Switch } from "@/components/ui/switch";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";
import { cn } from "@/lib/utils";

import { HINT } from "./parts";

/** A Settings page that is a list people keep: what it is for, its Add button, and the list. */
export function ListPart({ title, text, action, children }: { title: string; text: string; action?: ReactNode; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex min-w-0 flex-col gap-4">
      <div className="flex flex-wrap items-start gap-3">
        <div className="flex min-w-0 max-w-[720px] flex-1 basis-[260px] flex-col gap-1.5"><h2 id={id} className="m-0 text-[17px] font-semibold text-t1">{title}</h2><p className={HINT}>{text}</p></div>
        {action && <span className="ms-auto max-[760px]:ms-0">{action}</span>}
      </div>
      {children}
    </section>
  );
}

/** The rows' box: a hairline, radius 12, a line between two rows. */
export function ItemList({ className, ...props }: ComponentPropsWithRef<"ul">) {
  return <ul {...props} className={cn("m-0 list-none rounded-xl border border-line px-3.5 py-1.5", className)} />;
}

/** One row: its place, its name, what else is known about it, and its buttons. */
export function ItemRow({ place, handle, name, second, off, badges, actions, className, ...props }: Omit<ComponentPropsWithRef<"li">, "children"> & {
  place: number; handle?: ReactNode; name: string; second?: ReactNode; off?: boolean; badges?: ReactNode; actions?: ReactNode;
}) {
  return (
    <li {...props} className={cn("flex min-h-[52px] items-center gap-x-3 border-b border-line bg-surface py-2 last:border-0", className)}>
      {handle}
      <span aria-hidden="true" className="w-5 flex-none text-center font-mono text-[12.5px] tabular-nums text-t3">{place}</span>
      <div className="flex min-w-0 flex-1 basis-[120px] flex-wrap items-center gap-x-2.5 gap-y-1">
        <h3 dir="auto" className={cn("m-0 min-w-0 break-words text-[13.5px] font-medium ar:text-[14px]", off ? "text-t3" : "text-t1")}>{name}</h3>
        {second}
        {badges}
      </div>
      {actions && <div className="flex flex-none items-center gap-2.5">{actions}</div>}
    </li>
  );
}

/**
 * Whether a row is offered: a switch that asks first, then saves on the version on screen (ConfirmAction). It never
 * moves by itself: it follows the row once the server has agreed. The question stays the one that was asked while the
 * window closes, or while a colleague's change arrives, and what is saved is what it says.
 */
export function OfferSwitch({ name, active, offText, version, describe, run }: { name: string; active: boolean; offText: string; version: number; describe: (error: unknown) => string; run: (version: number, offered: boolean) => Promise<{ error?: unknown }> }) {
  const fill = useFilledBoardText();
  const [asking, setAsking] = useState(false);
  const [off, setOff] = useState(active); // what the open question does: it switches the row off
  return (
    <>
      <Switch checked={active} onCheckedChange={() => { setOff(active); setAsking(true); }} aria-label={fill("Offer {name}", { name })} />
      <ConfirmAction open={asking} onOpenChange={setAsking} version={version} describe={describe} run={(seen) => run(seen, !off)} danger={off}
        title={fill(off ? "Switch off {name}?" : "Switch on {name}?", { name })} description={<p>{fill(off ? offText : "It is offered again.")}</p>}
        confirmLabel={off ? "Switch off" : "Switch on"} success={fill(off ? "{name} is off." : "{name} is on again.", { name })} />
    </>
  );
}

export function EditButton({ name, ...props }: ComponentPropsWithRef<typeof Button> & { name: string }) {
  const fill = useFilledBoardText();
  return <Button type="button" variant="ghost" size="icon" className="size-7 text-t3" {...props} aria-label={fill("Edit {name}", { name })}><Pencil aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button>;
}
