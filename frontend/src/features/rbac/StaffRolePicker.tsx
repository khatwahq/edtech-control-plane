import { TriangleAlert } from "lucide-react";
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
  const assignable = roles.filter((role) => !role.is_system);
  return (
    <fieldset className="space-y-2">
      <legend className="mb-2 text-sm font-medium">Roles</legend>
      {assignable.length === 0 && <p className="text-sm text-gray-500">No assignable roles.</p>}
      {assignable.map((role) => {
        const dangerous = role.permissions.some(({ key }) => dangerousKeys.has(key));
        return (
          <label key={role.id} className="flex items-start gap-3 rounded-md border border-border px-3 py-2 text-sm">
            <input type="checkbox" checked={value.includes(role.id)} className="mt-1 accent-primary" onChange={(event) =>
              onChange(event.target.checked ? [...value, role.id] : value.filter((id) => id !== role.id))
            } />
            <span className="min-w-0">
              {role.name}
              {dangerous && <>
                <span className="ms-2 inline-flex items-center gap-1 rounded-md bg-amber-50 px-2 text-xs text-amber-700">
                  <TriangleAlert aria-hidden="true" size={14} /> Dangerous
                </span>
                <span className="block text-xs text-gray-500">Holds a dangerous permission: a permission they don't hold yet needs your authenticator code and starts 24 hours after it is granted (for an invitation, 24 hours after they activate).</span>
              </>}
            </span>
          </label>
        );
      })}
      <FormError message={errors?.join(" ")} />
    </fieldset>
  );
}
