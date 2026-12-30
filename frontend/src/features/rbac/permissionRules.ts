import type { Permission, Scope } from "./rbacApi";
import { PERMISSION_GROUPS } from "./permissionWords";

/** What this person may do with one permission: the scope a new grant gets, and whether it may change at all. */
export function permissionRule(permission: Permission, value: Record<string, Scope>, actorPermissions: Record<string, Scope>) {
  const selected = Object.hasOwn(value, permission.key) ? value[permission.key] : undefined;
  const held = Object.hasOwn(actorPermissions, permission.key) ? actorPermissions[permission.key] : undefined;
  const allowed = permission.scopes.filter((scope) => held === "all" || scope === held);
  const initialScope = allowed.includes("own") ? "own" : allowed[0];
  const disabled = selected ? !allowed.includes(selected) : !initialScope;
  return { selected, allowed, initialScope, disabled, restricted: disabled || allowed.length < permission.scopes.length };
}

/** Whether a role holds more than this person does: the server then refuses every change to it, its name included. */
export function beyondReach(catalog: Permission[], grants: { key: string; scope: Scope }[], actorPermissions: Record<string, Scope>): boolean {
  const known = new Set(catalog.map((permission) => permission.key));
  return grants.some(({ key, scope }) => {
    const held = Object.hasOwn(actorPermissions, key) ? actorPermissions[key] : undefined;
    return known.has(key) && held !== "all" && held !== scope;
  });
}

/** Every permission on or off, touching only what this person may change, as each switch would. */
export function setAll(catalog: Permission[], value: Record<string, Scope>, actorPermissions: Record<string, Scope>, on: boolean): Record<string, Scope> {
  const next = { ...value };
  for (const permission of catalog) {
    const { selected, initialScope, disabled } = permissionRule(permission, value, actorPermissions);
    if (disabled) continue;
    if (on && !selected && initialScope) next[permission.key] = initialScope;
    if (!on && selected) delete next[permission.key];
  }
  return next;
}

/** The catalog in the page's groups and order; a permission without a sentence of ours keeps the server's label, under "Other". */
export function groupedPermissions(catalog: Permission[]): { title: string; rows: { permission: Permission; text: string }[] }[] {
  const left = new Map(catalog.map((permission) => [permission.key, permission]));
  const groups = PERMISSION_GROUPS.map(({ title, texts }) => ({
    title,
    rows: Object.entries(texts).flatMap(([key, text]) => {
      const permission = left.get(key);
      left.delete(key);
      return permission ? [{ permission, text }] : [];
    }),
  }));
  return [...groups, { title: "Other", rows: [...left.values()].map((permission) => ({ permission, text: permission.label })) }].filter((group) => group.rows.length);
}
