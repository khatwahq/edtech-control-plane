import { useId } from "react";

import { StatusBadge } from "@/components/ui/status-badge";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Switch } from "@/components/ui/switch";
import { useT } from "@/i18n";
import { formatExactIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { groupedPermissions, permissionRule } from "./permissionRules";
import type { Grant, Permission, Scope } from "./rbacApi";

interface PermissionPickerProps {
  value: Record<string, Scope>;
  /** Left out when the role may only be read. */
  onChange?: (value: Record<string, Scope>) => void;
  catalog: Permission[];
  actorPermissions: Record<string, Scope>;
  grants?: Grant[];
}

function PermissionRow({ permission, text, value, onChange, actorPermissions, grant }: Omit<PermissionPickerProps, "catalog" | "grants"> & {
  permission: Permission;
  text: string;
  grant?: Grant;
}) {
  const id = useId();
  const fill = useFilledBoardText();
  const { language } = useT();
  const { key, scopes, dangerous } = permission;
  const { selected, allowed, initialScope, disabled, restricted } = permissionRule(permission, value, actorPermissions);
  const waiting = grant?.effective_at && Date.parse(grant.effective_at) > Date.now() ? grant.effective_at : undefined;
  const limited = Boolean(onChange) && restricted;
  const name = fill(text);
  const reach = selected && scopes.length > 1 ? selected : undefined;
  const reachText = (scope: Scope) => fill(scope === "own" ? "Only theirs" : "All · rule");

  function toggle(checked: boolean) {
    if (!checked) {
      const next = { ...value };
      delete next[key];
      onChange?.(next);
    } else if (initialScope) {
      onChange?.({ ...value, [key]: initialScope });
    }
  }

  return (
    <li className="flex min-h-[58px] flex-wrap items-center gap-x-3 gap-y-2 border-b border-line py-3 last:border-0">
      <Switch checked={Boolean(selected)} disabled={!onChange || disabled} onCheckedChange={toggle}
        aria-labelledby={`${id}-name`} aria-describedby={limited ? `${id}-limited` : undefined} />
      <span className={cn("flex min-w-0 flex-1 flex-col gap-0.5", reach && onChange && "max-[560px]:basis-[calc(100%-44px)]")}>
        <span id={`${id}-name`} dir="auto" className="block w-fit max-w-full text-[13.5px] font-medium leading-[1.5] text-t1">{name}</span>
        {limited && <span id={`${id}-limited`} className="text-[12px] text-t3">{fill("You can only give what you hold yourself.")}</span>}
        {waiting && <time dateTime={waiting} className="text-[12px] text-warn-text">{fill("Starts {when}", { when: formatExactIn(waiting, language) })}</time>}
      </span>
      {reach && !onChange && <span className="text-[12.5px] text-t3">{reachText(reach)}</span>}
      {reach && onChange && (
        <SegmentedControl size="sm" className="max-[560px]:ms-11" label={fill("How much of it: {name}", { name })} value={reach} onValueChange={(scope) => onChange({ ...value, [key]: scope as Scope })}
          options={(["own", "all"] as const).filter((scope) => scopes.includes(scope)).map((scope) => ({
            value: scope, label: reachText(scope),
            locked: scope !== reach && !allowed.includes(scope), lockedReason: fill("You can only give what you hold yourself."),
          }))} />
      )}
      {dangerous && <StatusBadge tone="warn">{fill("Asks each time")}</StatusBadge>}
    </li>
  );
}

/** The permissions of a role, one card per group and one switch per permission (Screen 41). */
export function PermissionPicker({ catalog, grants, ...props }: PermissionPickerProps) {
  const fill = useFilledBoardText();
  return (
    <>
      {groupedPermissions(catalog).map(({ title, rows }) => (
        <section key={title} aria-label={fill(title)} className="rounded-xl border border-line px-[18px] pb-1 pt-[18px]">
          <h3 className="m-0 border-b border-line pb-3.5 text-[15px] font-semibold text-t1">{fill(title)}</h3>
          <ul className="m-0 list-none p-0">
            {rows.map(({ permission, text }) => (
              <PermissionRow key={permission.key} permission={permission} text={text} grant={grants?.find((grant) => grant.key === permission.key)} {...props} />
            ))}
          </ul>
        </section>
      ))}
    </>
  );
}
