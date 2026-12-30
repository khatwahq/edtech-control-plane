import { useId } from "react";

import { Checkbox } from "@/components/ui/checkbox";
import { FormError } from "@/components/ui/field";
import { StatusBadge } from "@/components/ui/status-badge";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import type { Role } from "./rbacApi";

export interface RoleOptions {
  roles: Role[];
  dangerousKeys: Set<string>;
}

/** The roles a person may be given: never the Owner role (host commands only). */
export function StaffRolePicker({ roles, dangerousKeys, value, onChange, errors }: RoleOptions & {
  value: string[];
  onChange: (roles: string[]) => void;
  errors?: string[];
}) {
  const fill = useFilledBoardText();
  const id = useId();
  const assignable = roles.filter((role) => !role.is_system);
  return (
    <fieldset className="m-0 grid min-w-0 gap-2 border-0 p-0">
      <legend className="mb-2 p-0 text-[13px] font-medium text-t1">{fill("Roles")}</legend>
      {assignable.length === 0 && <p className="m-0 text-[13px] text-t3">{fill("There is no role to give yet. Make one in Roles first.")}</p>}
      {assignable.map((role) => {
        const dangerous = role.permissions.some(({ key }) => dangerousKeys.has(key));
        const checked = value.includes(role.id);
        return (
          <label key={role.id} className={cn("flex cursor-pointer items-start gap-3 rounded-lg border px-3.5 py-2.5", checked ? "border-primary bg-brand-soft" : "border-line")}>
            <Checkbox checked={checked} className="mt-0.5" aria-labelledby={`${id}-${role.id}`} aria-describedby={dangerous ? `${id}-${role.id}-wait` : undefined}
              onCheckedChange={(next) => onChange(next === true ? [...value, role.id] : value.filter((one) => one !== role.id))} />
            <span className="grid min-w-0 flex-1 gap-0.5">
              <span className="flex flex-wrap items-center gap-2">
                <span id={`${id}-${role.id}`} dir="auto" className="text-[13.5px] font-medium text-t1">{role.name}</span>
                {dangerous && <StatusBadge tone="warn">{fill("Sensitive")}</StatusBadge>}
              </span>
              {role.description && <span dir="auto" className="text-[12px] leading-[1.6] text-t3">{role.description}</span>}
              {dangerous && <span id={`${id}-${role.id}-wait`} className="text-[12px] leading-[1.6] text-t3">{fill("It holds a sensitive permission. One they do not have yet needs a new code from you, and starts 24 hours later (for an invitation, 24 hours after they sign in first).")}</span>}
            </span>
          </label>
        );
      })}
      <FormError message={errors?.map((text) => fill(text)).join(" ")} />
    </fieldset>
  );
}
