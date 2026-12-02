import type { Me, PermissionScope } from "@/lib/api/api";

/**
 * True if the server-reported permissions include `code` at `scope` or wider. Used only to shape the UI; the server
 * checks every request again (SECURITY_AND_PERMISSIONS.md §6).
 */
export function hasPermission(me: Me | undefined, code: string, scope: PermissionScope = "own"): boolean {
  // Own keys only: "constructor", "__proto__" and friends must never count as a grant.
  if (!me || !Object.hasOwn(me.permissions, code)) return false;
  const granted = me.permissions[code];
  if (granted !== "all" && granted !== "own") return false;
  return scope === "own" || granted === "all";
}
