import { KeyRound } from "lucide-react";
import { useState, type FormEvent } from "react";
import { toast } from "sonner";

import {
  AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogTitle, AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, FormError, Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";

import { replayMapEdits } from "./merge";
import { PermissionPicker } from "./PermissionPicker";
import {
  useCreateRoleMutation, useDeleteRoleMutation, useGetPermissionsQuery, useGetRolesQuery, useLazyGetRoleQuery, useUpdateRoleMutation,
  type Role, type Scope,
} from "./rbacApi";

function RoleForm({ role: currentRole, actorPermissions, onSaved }: {
  role?: Role;
  actorPermissions: Record<string, Scope>;
  onSaved: () => void;
}) {
  // Keep the opening values as the baseline if the list refreshes while editing.
  const [role] = useState(currentRole);
  const catalog = useGetPermissionsQuery();
  const [create, creation] = useCreateRoleMutation();
  const [update, updating] = useUpdateRoleMutation();
  const [loadRole, loading] = useLazyGetRoleQuery();
  const [loadError, setLoadError] = useState<unknown>(null);
  const saving = creation.isLoading || updating.isLoading || loading.isFetching;
  const error = loadError ?? creation.error ?? updating.error;
  const fields = fieldErrors(error);
  const [name, setName] = useState(role?.name ?? "");
  const [description, setDescription] = useState(role?.description ?? "");
  const [initialPermissions] = useState<Record<string, Scope>>(() =>
    Object.fromEntries((role?.permissions ?? []).map((grant) => [grant.key, grant.scope])),
  );

  const [permissions, setPermissions] = useState(initialPermissions);
  const newName = name.trim();
  const newDescription = description.trim();
  const permissionsChanged = Object.keys(initialPermissions).length !== Object.keys(permissions).length ||
    Object.entries(permissions).some(([key, scope]) => initialPermissions[key] !== scope);
  const changes = {
    ...(newName !== role?.name && { name: newName }),
    ...(newDescription !== role?.description && { description: newDescription }),
    ...(permissionsChanged && { permissions }),
  };

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!catalog.data || catalog.isError || saving) return;
    setLoadError(null);
    let result;
    if (role) {
      const edits: typeof changes = { ...changes };
      if (edits.permissions) {
        // The server replaces the whole map: replay this edit on the role as it is now, not as it was when opened.
        // unwrap: a failed read throws even when an older copy is still cached, so a stale map is never sent
        let fresh: Role;
        try {
          fresh = await loadRole(role.id).unwrap();
        } catch (failure) {
          return setLoadError(failure);
        }
        const current = Object.fromEntries(fresh.permissions.map((grant) => [grant.key, grant.scope]));
        edits.permissions = replayMapEdits(current, initialPermissions, permissions);
      }
      result = await update({ id: role.id, ...edits });
    } else {
      result = await create({ name: newName, description: newDescription, permissions });
    }
    if ("error" in result) return;
    toast.success(role ? "Role updated." : "Role created.");
    onSaved();
  }

  return (
    <DialogContent className="max-h-[90dvh] max-w-2xl overflow-y-auto" aria-describedby={undefined}>
      <DialogTitle>{role ? `Edit role ${role.name}` : "Create role"}</DialogTitle>
      <form onSubmit={submit} className="mt-4 space-y-4">
        <Field label="Name">
          <Input required maxLength={80} value={name} onChange={(event) => setName(event.target.value)} />
        </Field>
        <FormError message={fields.name?.join(" ")} />
        <Field label="Description">
          <Input maxLength={500} value={description} onChange={(event) => setDescription(event.target.value)} />
        </Field>
        <FormError message={fields.description?.join(" ")} />
        <h2 className="text-body font-semibold text-ink">Permissions</h2>
        {catalog.isError ? (
          <EmptyState icon={KeyRound} title="Could not load permissions" description={describeApiError(catalog.error)}
            action={<Button variant="secondary" onClick={() => void catalog.refetch()}>Try again</Button>} />
        ) : catalog.data ? (
          <PermissionPicker catalog={catalog.data} value={permissions} onChange={setPermissions}
            actorPermissions={actorPermissions} grants={role?.permissions} />
        ) : <Spinner />}
        <FormError message={fields.permissions?.join(" ")} />
        <FormError message={error && !Object.keys(fields).length ? describeApiError(error) : null} />
        <div className="flex justify-end gap-2">
          <DialogClose asChild><Button variant="secondary">Cancel</Button></DialogClose>
          <Button type="submit" disabled={saving || !newName || !catalog.data || catalog.isError || (role && !Object.keys(changes).length)}>{role ? "Save changes" : "Create role"}</Button>
        </div>
      </form>
    </DialogContent>
  );
}

function RoleEditor({ role, actorPermissions }: { role?: Role; actorPermissions: Record<string, Scope> }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant={role ? "secondary" : "primary"} size={role ? "sm" : "md"}>{role ? "Edit" : "Create role"}</Button>
      </DialogTrigger>
      {open && <RoleForm role={role} actorPermissions={actorPermissions} onSaved={() => setOpen(false)} />}
    </Dialog>
  );
}

function DeleteRole({ role }: { role: Role }) {
  const [open, setOpen] = useState(false);
  const [remove, state] = useDeleteRoleMutation();
  async function confirm() {
    if (role.holders || state.isLoading) return;
    const result = await remove(role.id);
    if ("error" in result) return;
    setOpen(false);
    toast.success("Role deleted.");
  }
  return (
    <AlertDialog open={open} onOpenChange={(next) => { state.reset(); setOpen(next); }}>
      <AlertDialogTrigger asChild><Button variant="ghost" size="sm">Delete</Button></AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogTitle>Delete role {role.name}?</AlertDialogTitle>
        <AlertDialogDescription>
          {role.holders === 0 ? "No users hold this role." : `Take this role from its ${role.holders} ${role.holders === 1 ? "holder" : "holders"} first.`}
        </AlertDialogDescription>
        <FormError message={state.error ? describeApiError(state.error) : null} />
        <div className="mt-4 flex justify-end gap-2">
          <AlertDialogCancel asChild><Button variant="secondary">Cancel</Button></AlertDialogCancel>
          <Button variant="danger" disabled={role.holders > 0 || state.isLoading} onClick={() => void confirm()}>Delete role</Button>
        </div>
      </AlertDialogContent>
    </AlertDialog>
  );
}

export function RolesPage() {
  const me = useMe();
  const canManage = hasPermission(me, "roles.manage");
  const roles = useGetRolesQuery();
  return (
    <section className="space-y-5">
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-h3 font-semibold text-ink">Roles</h1>
        {canManage && <RoleEditor actorPermissions={me.permissions} />}
      </div>
      {roles.isError ? (
        <EmptyState icon={KeyRound} title="Could not load roles" description={describeApiError(roles.error)}
          action={<Button variant="secondary" onClick={() => void roles.refetch()}>Try again</Button>} />
      ) : !roles.data ? <Spinner /> : !roles.data.length ? (
        <EmptyState icon={KeyRound} title="No roles yet" />
      ) : (
        <div className="overflow-x-auto rounded-card border border-border bg-surface">
          <table className="w-full text-start text-label text-ink">
            <thead className="bg-surface-soft text-ink-muted-on-soft">
              <tr>
                {["Name", "Description", "Permissions", "Holders", ...(canManage ? ["Actions"] : [])].map((label) =>
                  <th key={label} scope="col" className="px-4 py-3 text-start font-medium">{label}</th>,
                )}
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {roles.data.map((role) => {
                const waiting = role.permissions.filter((grant) => grant.effective_at && Date.parse(grant.effective_at) > Date.now());
                return (
                  <tr key={role.id}>
                    <th scope="row" className="px-4 py-3 text-start font-medium">
                      <span>{role.name}{role.is_system && " · read only"}</span>
                      {role.is_system && <span className="ms-2 rounded-control bg-info-soft px-2 py-0.5 text-caption text-info">System</span>}
                      {waiting.length > 0 && <span className="ms-2 rounded-control bg-warning-soft px-2 py-0.5 text-caption text-warning">Waiting</span>}
                    </th>
                    <td className="px-4 py-3 text-ink-muted">{role.description || "—"}</td>
                    <td className="px-4 py-3">
                      {role.permissions.length}
                      {waiting.map(({ key, effective_at }) => effective_at && (
                        <p key={key} className="text-caption text-ink-muted">
                          {key} · Waiting until <time dateTime={effective_at}>{new Date(effective_at).toLocaleString()}</time>
                        </p>
                      ))}
                    </td>
                    <td className="px-4 py-3">{role.holders}</td>
                    {canManage && <td className="px-4 py-3">
                      {!role.is_system && <div className="flex gap-2">
                        <RoleEditor role={role} actorPermissions={me.permissions} />
                        <DeleteRole role={role} />
                      </div>}
                    </td>}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
