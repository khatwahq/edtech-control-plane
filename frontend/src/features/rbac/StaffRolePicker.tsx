import { TriangleAlert } from "lucide-react";
import { useId } from "react";

import { FormError } from "@/components/ui/field";
import type { Role } from "./rbacApi";

export interface RoleOptions {
  roles: Role[];
  dangerousKeys: Set<string>;
}

export function StaffRolePicker({ roles, dangerousKeys, value, onChange, errors }: RoleOptions & {
  value: string[];
  onChange: (roles: string[]) => void;
  errors?: string[];
}) {
  const pickerId = useId();
  const assignable = roles.filter((role) => !role.is_system);
  return (
    <fieldset className="space-y-2">
      <legend className="mb-2 text-sm font-medium">Roles</legend>
      {assignable.length === 0 && <p className="text-sm text-gray-500">No assignable roles.</p>}
      {assignable.map((role) => {
        const id = `${pickerId}-${role.id}`;
        const dangerous = role.permissions.some(({ key }) => dangerousKeys.has(key));
        const description = role.description?.trim();
        const count = role.permissions.length;
        const details = [description && `${id}-description`, `${id}-count`, dangerous && `${id}-warning`]
          .filter(Boolean).join(" ");
        return (
          <label key={role.id} className="flex items-start gap-3 rounded-md border border-border px-3 py-2 text-sm">
            <input type="checkbox" checked={value.includes(role.id)} className="mt-1 accent-primary"
              aria-labelledby={`${id}-name`}
              aria-describedby={details}
              onChange={(event) =>
                onChange(event.target.checked ? [...value, role.id] : value.filter((id) => id !== role.id))
              } />
            <span className="min-w-0 flex-1">
              <span id={`${id}-name`}>{role.name}</span>
              {dangerous && (
                <span className="ms-2 inline-flex items-center gap-1 rounded-md bg-amber-50 px-2 text-xs text-amber-700">
                  <TriangleAlert aria-hidden="true" size={14} /> Dangerous
                </span>
              )}
              <span className="flex flex-wrap gap-x-1 text-sm text-muted-foreground">
                {description && <>
                  <span id={`${id}-description`} className="min-w-0 break-words">{description}</span>
                  <span aria-hidden="true">·</span>
                </>}
                <span id={`${id}-count`} className="shrink-0 whitespace-nowrap">{count} {count === 1 ? "permission" : "permissions"}</span>
              </span>
              {dangerous && (
                <span id={`${id}-warning`} className="block text-xs text-gray-500">Holds a dangerous permission: a permission they don't hold yet needs your authenticator code and starts 24 hours after it is granted (for an invitation, 24 hours after they activate).</span>
              )}
            </span>
          </label>
        );
      })}
      <FormError message={errors?.join(" ")} />
    </fieldset>
  );
}
