import { TriangleAlert } from "lucide-react";
import { useId } from "react";

import type { Grant, Permission, Scope } from "./rbacApi";

interface PermissionPickerProps {
  value: Record<string, Scope>;
  onChange: (value: Record<string, Scope>) => void;
  catalog: Permission[];
  actorPermissions: Record<string, Scope>;
  grants?: Grant[];
}

function PermissionOption({ permission, value, onChange, actorPermissions, grant }: Omit<PermissionPickerProps, "catalog" | "grants"> & {
  permission: Permission;
  grant?: Grant;
}) {
  const id = useId();
  const { key, label, scopes, dangerous } = permission;
  const selected = Object.hasOwn(value, key) ? value[key] : undefined;
  const held = Object.hasOwn(actorPermissions, key) ? actorPermissions[key] : undefined;
  const allowed = scopes.filter((scope) => held === "all" || scope === held);
  const initialScope = allowed.includes("own") ? "own" : allowed[0];
  const disabled = selected ? !allowed.includes(selected) : !initialScope;
  const restricted = disabled || allowed.length < scopes.length;
  const waitingUntil = grant?.effective_at;

  function toggle() {
    if (selected) {
      const next = { ...value };
      delete next[key];
      onChange(next);
    } else if (initialScope) {
      onChange({ ...value, [key]: initialScope });
    }
  }

  return (
    <div className="space-y-2 border-t border-border p-3 text-label">
      <div className="flex flex-wrap items-center gap-2">
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={Boolean(selected)} disabled={disabled} onChange={toggle}
            aria-describedby={restricted ? id : undefined} />
          <span className="font-medium text-ink">{label}</span>
          <span className="text-caption text-ink-muted">{key}</span>
        </label>
        {dangerous && (
          <span className="inline-flex items-center gap-1 rounded-control bg-warning-soft px-2 py-0.5 text-caption text-warning">
            <TriangleAlert className="size-3.5" aria-hidden="true" /> Dangerous
          </span>
        )}
      </div>
      {dangerous && <p className="text-caption text-ink-muted">Granting it needs a fresh authenticator code, and holders get it only after a 24-hour wait. All Owners are notified.</p>}
      {selected && scopes.length > 1 && (
        <fieldset className="flex gap-4">
          <legend className="sr-only">Scope for {label}</legend>
          {scopes.map((scope) => (
            <label key={scope} className="flex items-center gap-1.5">
              <input type="radio" name={id} checked={selected === scope} disabled={!allowed.includes(scope)}
                aria-describedby={!allowed.includes(scope) ? id : undefined}
                onChange={() => onChange({ ...value, [key]: scope })} />
              {scope === "all" ? "All" : "Own"}
            </label>
          ))}
        </fieldset>
      )}
      {restricted && <p id={id} className="text-caption text-ink-muted">You can only grant what you hold at this scope.</p>}
      {waitingUntil && Date.parse(waitingUntil) > Date.now() && (
        <p className="text-caption text-warning">Waiting until <time dateTime={waitingUntil}>{new Date(waitingUntil).toLocaleString()}</time></p>
      )}
    </div>
  );
}

export function PermissionPicker({ catalog, grants, ...props }: PermissionPickerProps) {
  const groups = new Map<string, Permission[]>();
  for (const permission of catalog) {
    const prefix = permission.key.split(".", 1)[0] ?? permission.key;
    const group = groups.get(prefix);
    if (group) group.push(permission);
    else groups.set(prefix, [permission]);
  }
  return (
    <div className="space-y-3">
      {Array.from(groups, ([prefix, permissions]) => (
        <fieldset key={prefix} className="rounded-control border border-border">
          <legend className="ms-2 px-1">
            <h3 className="text-label font-semibold capitalize text-ink">{prefix}</h3>
          </legend>
          {permissions.map((permission) => (
            <PermissionOption key={permission.key} permission={permission}
              grant={grants?.find((grant) => grant.key === permission.key)} {...props} />
          ))}
        </fieldset>
      ))}
    </div>
  );
}
