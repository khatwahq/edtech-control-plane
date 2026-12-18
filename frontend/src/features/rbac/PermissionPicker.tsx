import {
  Building2, KeyRound, LogIn, Package, ScrollText, Server, Shield, TriangleAlert, Users, type LucideIcon,
} from "lucide-react";
import { useId, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { formatExact } from "@/lib/datetime";

import type { Grant, Permission, Scope } from "./rbacApi";

interface PermissionPickerProps {
  value: Record<string, Scope>;
  onChange: (value: Record<string, Scope>) => void;
  catalog: Permission[];
  actorPermissions: Record<string, Scope>;
  grants?: Grant[];
}

/** The icon of a permission group, as the CRM's role editor shows one per module tab. */
const GROUP_ICONS: Record<string, LucideIcon> = {
  clients: Building2, servers: Server, releases: Package, roles: KeyRound, users: Users, audit: ScrollText, sessions: LogIn,
};

/** What this person may do with one permission: the scope a new grant gets, and whether it may change at all. */
function rule(permission: Permission, value: Record<string, Scope>, actorPermissions: Record<string, Scope>) {
  const selected = Object.hasOwn(value, permission.key) ? value[permission.key] : undefined;
  const held = Object.hasOwn(actorPermissions, permission.key) ? actorPermissions[permission.key] : undefined;
  const allowed = permission.scopes.filter((scope) => held === "all" || scope === held);
  const initialScope = allowed.includes("own") ? "own" : allowed[0];
  const disabled = selected ? !allowed.includes(selected) : !initialScope;
  return { selected, allowed, initialScope, disabled, restricted: disabled || allowed.length < permission.scopes.length };
}

function PermissionCard({ permission, value, onChange, actorPermissions, grant }: Omit<PermissionPickerProps, "catalog" | "grants"> & {
  permission: Permission;
  grant?: Grant;
}) {
  const id = useId();
  const { key, label, scopes, dangerous } = permission;
  const { selected, allowed, initialScope, disabled, restricted } = rule(permission, value, actorPermissions);
  const waitingUntil = grant?.effective_at;

  function toggle(checked: boolean) {
    if (!checked) {
      const next = { ...value };
      delete next[key];
      onChange(next);
    } else if (initialScope) {
      onChange({ ...value, [key]: initialScope });
    }
  }

  return (
    <div className="flex items-center justify-between gap-3 p-4 border rounded-lg bg-gray-50">
      <div className="flex-1 min-w-0 space-y-2">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span id={`${id}-name`} className="font-medium">{label}</span>
            {dangerous && (
              <span className="inline-flex items-center gap-1 rounded-md bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-800">
                <TriangleAlert className="size-3.5" aria-hidden="true" /> Dangerous
              </span>
            )}
          </div>
          <div className="text-sm text-gray-600" dir="ltr">{key}</div>
        </div>
        {dangerous && <p className="text-xs text-gray-600">Granting it needs a fresh authenticator code, and holders get it only after a 24-hour wait. All Owners are notified.</p>}
        {selected && scopes.length > 1 && (
          <fieldset className="flex gap-4 text-sm">
            <legend className="sr-only">Scope for {label}</legend>
            {scopes.map((scope) => (
              <label key={scope} className="flex items-center gap-1.5 cursor-pointer">
                <input type="radio" name={id} className="accent-primary cursor-pointer disabled:cursor-not-allowed"
                  checked={selected === scope} disabled={!allowed.includes(scope)}
                  aria-describedby={!allowed.includes(scope) ? `${id}-restricted` : undefined}
                  onChange={() => onChange({ ...value, [key]: scope })} />
                {scope === "all" ? "All" : "Own"}
              </label>
            ))}
          </fieldset>
        )}
        {restricted && <p id={`${id}-restricted`} className="text-xs text-gray-600">You can only grant permissions you have, with the same or more limited access.</p>}
        {waitingUntil && Date.parse(waitingUntil) > Date.now() && (
          <p className="text-xs text-amber-800">Waiting until <time dateTime={waitingUntil}>{formatExact(waitingUntil)}</time></p>
        )}
      </div>
      <Switch checked={Boolean(selected)} disabled={disabled} onCheckedChange={toggle}
        aria-labelledby={`${id}-name`} aria-describedby={restricted ? `${id}-restricted` : undefined} />
    </div>
  );
}

/**
 * The CRM's role editor permissions: one tab per group (scroll arrows when they overflow), Select All / Clear All per
 * group, and a grid of permission cards with a switch each. Select All and Clear All change only what this person
 * may change, as each switch would.
 */
export function PermissionPicker({ catalog, grants, ...props }: PermissionPickerProps) {
  const groups = new Map<string, Permission[]>();
  for (const permission of catalog) {
    const prefix = permission.key.split(".", 1)[0] ?? permission.key;
    const group = groups.get(prefix);
    if (group) group.push(permission);
    else groups.set(prefix, [permission]);
  }
  const [active, setActive] = useState(() => groups.keys().next().value ?? "");
  const tabs = useRef<HTMLDivElement>(null);
  const { value, onChange, actorPermissions } = props;

  function selectAll(permissions: Permission[], on: boolean) {
    const next = { ...value };
    for (const permission of permissions) {
      const { selected, initialScope, disabled } = rule(permission, value, actorPermissions);
      if (disabled) continue;
      if (on && !selected && initialScope) next[permission.key] = initialScope;
      if (!on && selected) delete next[permission.key];
    }
    onChange(next);
  }

  return (
    <Tabs value={active} onValueChange={setActive} className="w-full">
      <div className="relative flex items-center w-full gap-2">
        <Button type="button" variant="outline" size="sm" className="shrink-0 h-8 w-8 p-0" aria-label="Scroll the groups left"
          onClick={() => tabs.current?.scrollBy({ left: -200, behavior: "smooth" })}>←</Button>
        <div ref={tabs} className="flex-1 overflow-x-auto scrollbar-hide">
          <TabsList aria-label="Permission groups" className="inline-flex w-auto">
            {Array.from(groups.keys(), (prefix) => {
              const Icon = GROUP_ICONS[prefix] ?? Shield;
              return (
                <TabsTrigger key={prefix} value={prefix}
                  className="flex items-center gap-2 text-xs px-3 py-2 rounded-md bg-white hover:bg-gray-200 transition-all whitespace-nowrap capitalize">
                  <Icon className="w-4 h-4" aria-hidden="true" />
                  <span>{prefix}</span>
                </TabsTrigger>
              );
            })}
          </TabsList>
        </div>
        <Button type="button" variant="outline" size="sm" className="shrink-0 h-8 w-8 p-0" aria-label="Scroll the groups right"
          onClick={() => tabs.current?.scrollBy({ left: 200, behavior: "smooth" })}>→</Button>
      </div>
      {Array.from(groups, ([prefix, permissions]) => {
        const Icon = GROUP_ICONS[prefix] ?? Shield;
        return (
          <TabsContent key={prefix} value={prefix} className="space-y-4">
            <div role="group" aria-label={prefix} className="space-y-4">
              <div className="flex items-center justify-between">
                <h3 className="font-semibold flex items-center gap-2">
                  <Icon className="w-4 h-4" aria-hidden="true" />
                  <span><span className="capitalize">{prefix}</span> Permissions</span>
                </h3>
                <div className="flex items-center gap-2">
                  <Button type="button" variant="outline" size="sm" onClick={() => selectAll(permissions, true)}>Select All</Button>
                  <Button type="button" variant="outline" size="sm" onClick={() => selectAll(permissions, false)}>Clear All</Button>
                </div>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {permissions.map((permission) => (
                  <PermissionCard key={permission.key} permission={permission}
                    grant={grants?.find((grant) => grant.key === permission.key)} {...props} />
                ))}
              </div>
            </div>
          </TabsContent>
        );
      })}
    </Tabs>
  );
}
