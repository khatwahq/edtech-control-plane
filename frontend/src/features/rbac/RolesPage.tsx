import { Activity, Edit, KeyRound, Plus, Search, Settings, Trash2, Users } from "lucide-react";
import { useId, useMemo, useState, type FormEvent } from "react";
import { toast } from "sonner";

import {
  AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogTitle, AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Dialog, DialogClose, DialogContent, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { TableSkeleton } from "@/components/ui/TableSkeleton";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import { formatExact } from "@/lib/datetime";

import { replayMapEdits } from "./merge";
import { PermissionPicker } from "./PermissionPicker";
import {
  staleCurrent, useCreateRoleMutation, useDeleteRoleMutation, useGetPermissionsQuery, useGetRolesQuery, useUpdateRoleMutation,
  type Role, type Scope,
} from "./rbacApi";

const grantMap = (role?: Role): Record<string, Scope> =>
  Object.fromEntries((role?.permissions ?? []).map((grant) => [grant.key, grant.scope]));

function RoleForm({ role: currentRole, actorPermissions, onSaved }: {
  role?: Role;
  actorPermissions: Record<string, Scope>;
  onSaved: () => void;
}) {
  // The role these edits are made on, at its version: the opening values (kept if the list refreshes while editing),
  // or the current role a 409 stale_version sent back.
  const [role, setRole] = useState(currentRole);
  const catalog = useGetPermissionsQuery();
  const [create, creation] = useCreateRoleMutation();
  const [update, updating] = useUpdateRoleMutation();
  const saving = creation.isLoading || updating.isLoading;
  const error = creation.error ?? updating.error;
  const fields = fieldErrors(error);
  const [name, setName] = useState(role?.name ?? "");
  const [description, setDescription] = useState(role?.description ?? "");
  const initialPermissions = useMemo(() => grantMap(role), [role]);
  const formId = useId();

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
    const result = role
      ? await update({ id: role.id, version: role.version, ...changes })
      : await create({ name: newName, description: newDescription, permissions });
    if ("error" in result) {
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
    toast.success(role ? "Role updated." : "Role created.");
    onSaved();
  }

  return (
    <DialogContent className="max-w-4xl max-h-[90vh] overflow-y-auto" aria-describedby={undefined}>
      <DialogHeader>
        <DialogTitle className="flex items-center gap-2">
          <Settings className="w-5 h-5" aria-hidden="true" />
          {role ? `Edit role: ${role.name}` : "Add role"}
        </DialogTitle>
      </DialogHeader>
      <form onSubmit={submit} className="space-y-6 overflow-x-auto">
        <div className="space-y-4">
          <div>
            <label htmlFor={`${formId}-name`} className="text-sm font-medium mb-2 block">Role name *</label>
            <Input id={`${formId}-name`} required maxLength={80} value={name} placeholder="Enter role name" className="w-full"
              onChange={(event) => setName(event.target.value)} />
            <FormError message={fields.name?.join(" ")} />
          </div>
          <div>
            <label htmlFor={`${formId}-description`} className="text-sm font-medium mb-2 block">Description</label>
            <Textarea id={`${formId}-description`} maxLength={500} value={description} placeholder="Enter role description"
              className="w-full" rows={3} onChange={(event) => setDescription(event.target.value)} />
            <FormError message={fields.description?.join(" ")} />
          </div>
        </div>
        <div className="space-y-4">
          <h2 className="text-lg font-semibold">{role ? "Update permissions" : "Permissions"}</h2>
          {catalog.isError ? (
            <EmptyState icon={KeyRound} title="Could not load permissions" description={describeApiError(catalog.error)}
              action={<Button type="button" variant="outline" onClick={() => void catalog.refetch()}>Try again</Button>} />
          ) : catalog.data ? (
            <PermissionPicker catalog={catalog.data} value={permissions} onChange={setPermissions}
              actorPermissions={actorPermissions} grants={role?.permissions} />
          ) : <Spinner />}
          <FormError message={fields.permissions?.join(" ")} />
        </div>
        <FormError message={error && !Object.keys(fields).length ? describeApiError(error) : null} />
        <DialogFooter className="gap-2">
          <DialogClose asChild><Button type="button" variant="outline" disabled={saving}>Cancel</Button></DialogClose>
          <Button type="submit" disabled={saving || !newName || !catalog.data || catalog.isError || (role && !Object.keys(changes).length)}>
            {saving ? (
              <>
                <div className="animate-spin rounded-full h-4 w-4 border-b-2 border-white mr-2" aria-hidden="true"></div>
                {role ? "Updating..." : "Creating..."}
              </>
            ) : role ? "Update role" : "Create role"}
          </Button>
        </DialogFooter>
      </form>
    </DialogContent>
  );
}

function RoleEditor({ role, actorPermissions }: { role?: Role; actorPermissions: Record<string, Scope> }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        {role ? (
          <Button type="button" variant="ghost" size="sm" aria-label="Edit"
            className="h-8 w-8 p-0 text-blue-600 hover:text-blue-800 hover:bg-blue-50"><Edit className="h-4 w-4" /></Button>
        ) : (
          <Button type="button" className="flex items-center gap-2" size="lg"><Plus className="w-4 h-4" />Add role</Button>
        )}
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
      <AlertDialogTrigger asChild>
        <Button type="button" variant="ghost" size="sm" aria-label="Delete"
          className="h-8 w-8 p-0 text-red-600 hover:text-red-800 hover:bg-red-50"><Trash2 className="h-4 w-4" /></Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogTitle>Delete role {role.name}?</AlertDialogTitle>
        <AlertDialogDescription>
          {role.holders === 0 ? "No users hold this role." : `Take this role from its ${role.holders} ${role.holders === 1 ? "holder" : "holders"} first.`}
        </AlertDialogDescription>
        <FormError message={state.error ? describeApiError(state.error) : null} />
        <div className="flex flex-col-reverse sm:flex-row sm:justify-end sm:space-x-2">
          <AlertDialogCancel asChild><Button type="button" variant="outline">Cancel</Button></AlertDialogCancel>
          <Button type="button" variant="destructive" disabled={role.holders > 0 || state.isLoading} onClick={() => void confirm()}>Delete role</Button>
        </div>
      </AlertDialogContent>
    </AlertDialog>
  );
}

/** Roles, in the Settings area: the CRM's role management (search, Add role, the roles table, the role editor). */
export function RolesPage() {
  const me = useMe();
  const canManage = hasPermission(me, "roles.manage");
  const roles = useGetRolesQuery();
  const catalog = useGetPermissionsQuery();
  const permissionLabels = new Map(catalog.data?.map(({ key, label }) => [key, label.trim()]));
  const [search, setSearch] = useState("");
  const shown = (roles.data ?? []).filter((role) =>
    `${role.name} ${role.description}`.toLowerCase().includes(search.trim().toLowerCase()));
  return (
    <section className="space-y-6">
      <h1 className="text-2xl font-medium">Roles</h1>
      <div className="flex items-center justify-between gap-4">
        <div className="relative flex-1 max-w-md">
          <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 text-gray-400 w-4 h-4" aria-hidden="true" />
          <Input type="search" aria-label="Search roles" placeholder="Search roles" value={search} maxLength={100}
            onChange={(event) => setSearch(event.target.value)} className="pl-10 bg-white" />
        </div>
        {canManage && <RoleEditor actorPermissions={me.permissions} />}
      </div>
      {roles.isError ? (
        <EmptyState icon={KeyRound} title="Could not load roles" description={describeApiError(roles.error)}
          action={<Button type="button" variant="outline" onClick={() => void roles.refetch()}>Try again</Button>} />
      ) : !roles.data ? <TableSkeleton label="Loading roles" /> : (
        <div className="rounded-md border bg-white">
          <Table aria-label="Roles">
            <TableHeader className="bg-gray-50">
              <TableRow>
                {["Role name", "Users", "Permissions", ...(canManage ? ["Actions"] : [])].map((label) =>
                  <TableHead key={label} scope="col">{label}</TableHead>)}
              </TableRow>
            </TableHeader>
            <TableBody>
              {!shown.length ? (
                <TableRow><TableCell colSpan={canManage ? 4 : 3} className="h-24 text-center">
                  {roles.data.length ? "No matching roles." : "No roles yet."}
                </TableCell></TableRow>
              ) : shown.map((role) => {
                const waiting = role.permissions.filter((grant) => grant.effective_at && Date.parse(grant.effective_at) > Date.now());
                return (
                  <TableRow key={role.id}>
                    <TableCell>
                      <div className="flex flex-col">
                        <div className="font-semibold text-gray-900">
                          <span>{role.name}{role.is_system && " · read only"}</span>
                          {role.is_system && <Badge variant="silver" className="ms-2">System</Badge>}
                          {waiting.length > 0 && <Badge variant="orange" className="ms-2">Waiting</Badge>}
                        </div>
                        <div className="text-sm text-gray-500">{role.description || "—"}</div>
                      </div>
                    </TableCell>
                    <TableCell>
                      <div className="flex items-center gap-2">
                        <Users className="w-4 h-4 text-blue-500" aria-hidden="true" />
                        <span className="font-medium">{role.holders}</span>
                      </div>
                    </TableCell>
                    <TableCell>
                      <div className="flex items-center gap-2">
                        <Activity className="w-4 h-4 text-green-500" aria-hidden="true" />
                        <span className="font-medium">{role.permissions.length}</span>
                      </div>
                      {waiting.map(({ key, effective_at }) => {
                        const label = permissionLabels.get(key);
                        return effective_at && (
                          <p key={key} className="text-xs text-muted-foreground">
                            <span className="text-sm font-medium text-foreground">{label || key}</span>
                            {label && <> <bdi className="text-xs">{key}</bdi></>}
                            <span className="block">Waiting until <time dateTime={effective_at}>{formatExact(effective_at)}</time></span>
                          </p>
                        );
                      })}
                    </TableCell>
                    {canManage && <TableCell>
                      {!role.is_system && <div className="flex items-center gap-2">
                        <RoleEditor role={role} actorPermissions={me.permissions} />
                        <DeleteRole role={role} />
                      </div>}
                    </TableCell>}
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </div>
      )}
    </section>
  );
}
