import { type FormEvent, useEffect, useId, useMemo, useState } from "react";
import { MoreHorizontal } from "lucide-react";
import { toast } from "sonner";

import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { StatusBadge } from "@/components/ui/status-badge";
import { Textarea } from "@/components/ui/textarea";
import { fieldErrors } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { rbacErrorText } from "./errors";
import { replayMapEdits } from "./merge";
import { PermissionPicker } from "./PermissionPicker";
import { setAll } from "./permissionRules";
import { type Permission, type Role, type Scope, staleCurrent, useCreateRoleMutation, useDeleteRoleMutation, useUpdateRoleMutation } from "./rbacApi";
import { useRoleNames } from "./staffWords";

const grantMap = (role?: Role): Record<string, Scope> => Object.fromEntries((role?.permissions ?? []).map((grant) => [grant.key, grant.scope]));

function DeleteRole({ role, onClose, onDeleted }: { role: Role; onClose: () => void; onDeleted: () => void }) {
  const fill = useFilledBoardText();
  const [remove, state] = useDeleteRoleMutation();
  // someone was given the role while this window was open: the server says so, the list here does not yet
  const taken = (state.error as Partial<ApiError> | undefined)?.code === "role_in_use";
  const held = role.holders > 0 || taken;
  async function confirm() {
    if (held || state.isLoading) return;
    const result = await remove(role.id);
    if ("error" in result) return;
    toast.success(fill("Role deleted."));
    onDeleted();
  }
  return (
    <AlertDialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <AlertDialogContent>
        <AlertDialogTitle>{fill("Delete role {name}?", { name: role.name })}</AlertDialogTitle>
        <AlertDialogDescription>{fill(held ? "Some people still hold this role. Take it from them in Team first." : "No one holds this role.")}</AlertDialogDescription>
        <FormError message={state.error && !taken ? rbacErrorText(state.error, fill) : null} />
        <AlertDialogFooter>
          <AlertDialogCancel asChild><Button variant="ghost">{fill("Go back")}</Button></AlertDialogCancel>
          <Button variant="dangerConfirm" loading={state.isLoading} disabled={held} onClick={() => void confirm()}>{fill("Delete role")}</Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

/**
 * One role: its name, its permissions, and Save. Without `canEdit` everything is shown and nothing changes. A new role
 * starts with its name. `onDirty` tells the page there is work to lose.
 */
export function RoleEditor({ role: currentRole, canEdit, note, catalog, actorPermissions, onDirty, onSaved, onDeleted }: {
  role?: Role;
  canEdit: boolean;
  /** Why the role cannot be changed, in a sentence. */
  note?: string;
  catalog: Permission[];
  actorPermissions: Record<string, Scope>;
  onDirty: (dirty: boolean) => void;
  onSaved: (role: Role) => void;
  onDeleted: () => void;
}) {
  // The role these edits are made on, at its version: the opening values (kept if the list refreshes while editing),
  // or the current role a 409 stale_version sent back.
  const [role, setRole] = useState(currentRole);
  const fill = useFilledBoardText();
  const names = useRoleNames();
  const formId = useId();
  const [create, creation] = useCreateRoleMutation();
  const [update, updating] = useUpdateRoleMutation();
  const saving = creation.isLoading || updating.isLoading;
  const error = creation.error ?? updating.error;
  const fields = fieldErrors(error);
  const say = (texts?: string[]) => texts?.map((text) => fill(text)).join(" ");
  const [name, setName] = useState(role?.name ?? "");
  const [description, setDescription] = useState(role?.description ?? "");
  const [naming, setNaming] = useState(!role);
  const [deleting, setDeleting] = useState(false);
  const initialPermissions = useMemo(() => grantMap(role), [role]);
  // read only, it shows the role as the list has it now, never an edit that can no longer be saved
  const kept = canEdit ? role : currentRole;
  const [permissions, setPermissions] = useState(initialPermissions);

  const newName = name.trim();
  const newDescription = description.trim();
  const permissionsChanged = Object.keys(initialPermissions).length !== Object.keys(permissions).length ||
    Object.entries(permissions).some(([key, scope]) => initialPermissions[key] !== scope);
  const changes = {
    ...(newName !== (role?.name ?? "") && { name: newName }),
    ...(newDescription !== (role?.description ?? "") && { description: newDescription }),
    ...(permissionsChanged && { permissions }),
  };
  const dirty = canEdit && Object.keys(changes).length > 0;
  useEffect(() => onDirty(dirty), [dirty, onDirty]);
  const addsSensitive = catalog.some((one) => one.dangerous && Object.hasOwn(permissions, one.key) && !Object.hasOwn(initialPermissions, one.key));

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!canEdit || saving || !newName || !dirty) return;
    const result = role
      ? await update({ id: role.id, version: role.version, ...changes })
      : await create({ name: newName, description: newDescription, permissions });
    if (result.error || !result.data) {
      const current = role && staleCurrent<Role>(result.error);
      if (current) {
        // Changed by someone else meanwhile: nothing was saved. Show the role as it is now with this person's own
        // edits replayed on it, to review and save again (on the new version).
        setPermissions(replayMapEdits(grantMap(current), initialPermissions, permissions));
        if (newName === role.name) setName(current.name);
        if (newDescription === role.description) setDescription(current.description);
        setRole(current);
      }
      return;
    }
    const saved = result.data;
    toast.success(fill(role ? "Role saved." : "Role created."));
    // the saved role is the new baseline: the editor stays open on it
    setRole(saved);
    setName(saved.name);
    setDescription(saved.description);
    setPermissions(grantMap(saved));
    setNaming(false);
    onDirty(false);
    onSaved(saved);
  }

  const title = role ? names([role]) : fill("New role");
  return (
    <form onSubmit={submit} aria-label={title} className="flex min-w-0 flex-col gap-5">
      <div className="flex min-h-7 flex-wrap items-center gap-x-2.5 gap-y-3">
        <h2 dir="auto" className="m-0 min-w-0 break-words text-[17px] font-semibold text-t1">{title}</h2>
        <StatusBadge>{fill(role?.is_system ? "System role · read only" : "Custom role")}</StatusBadge>
        {canEdit && (
          <span className="ms-auto flex flex-wrap items-center gap-2">
            <Button type="button" variant="ghost" size="compact" disabled={saving} onClick={() => setPermissions(setAll(catalog, permissions, actorPermissions, true))}>{fill("Select all")}</Button>
            <Button type="button" variant="ghost" size="compact" disabled={saving} onClick={() => setPermissions(setAll(catalog, permissions, actorPermissions, false))}>{fill("Clear all")}</Button>
            <Button type="submit" size="compact" loading={saving} disabled={!newName || !dirty}>{fill("Save role")}</Button>
            {role && (
              <DropdownMenu>
                <DropdownMenuTrigger asChild><Button type="button" variant="ghost" size="icon" aria-label={`${fill("Actions")} ${title}`} className="size-7 text-t3"><MoreHorizontal aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button></DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem onSelect={() => setNaming(true)}>{fill("Name and description")}</DropdownMenuItem>
                  <DropdownMenuItem onSelect={() => setDeleting(true)}>{fill("Delete role")}</DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            )}
          </span>
        )}
      </div>
      {note && <p className="m-0 text-[13px] leading-[1.65] text-t2">{note}</p>}
      <FormError message={canEdit && error && !Object.keys(fields).length ? rbacErrorText(error, fill) : null} />
      <FormError message={say(fields.permissions)} />
      {canEdit && addsSensitive && <p role="status" className="m-0 rounded-lg bg-warn-tint px-3.5 py-3 text-[13px] leading-[1.65] text-warn-text">{fill("Giving a permission that asks each time needs a new code from you. The people with this role get it 24 hours later, and every Owner is told.")}</p>}
      {canEdit && (naming || fields.name || fields.description) && (
        <fieldset disabled={saving} className="m-0 grid min-w-0 gap-4 rounded-xl border border-line p-[18px]">
          <Field label={fill("Role name")}><Input id={`${formId}-name`} required maxLength={80} dir="auto" value={name} onChange={(event) => setName(event.target.value)} /></Field>
          <FormError message={say(fields.name)} />
          <Field label={fill("What this role is for (optional)")}><Textarea id={`${formId}-description`} rows={2} maxLength={500} dir="auto" value={description} onChange={(event) => setDescription(event.target.value)} /></Field>
          <FormError message={say(fields.description)} />
        </fieldset>
      )}
      <PermissionPicker catalog={catalog} value={canEdit ? permissions : grantMap(kept)} onChange={canEdit && !saving ? setPermissions : undefined} actorPermissions={actorPermissions} grants={kept?.permissions} />
      {deleting && role && <DeleteRole role={role} onClose={() => setDeleting(false)} onDeleted={() => { setDeleting(false); onDeleted(); }} />}
    </form>
  );
}
