import { useState } from "react";
import { toast } from "sonner";

import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogTitle, AlertDialogTrigger } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/input";
import { useMe } from "@/features/auth/useMe";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";

import { replayListEdits, sameMembers } from "./merge";
import { type StaffUser, staleCurrent, useCancelInvitationMutation, useDeactivateUserMutation, useReinviteUserMutation, useResendInvitationMutation, useSetUserRolesMutation } from "./rbacApi";
import { availableActions, type StaffAction } from "./staffActions";
import { StaffRolePicker, type RoleOptions } from "./StaffRolePicker";

const statusLabels = { invited: "Invited", active: "Active", inactive: "Deactivated" };
const statusStyles = { invited: "bg-info-soft text-info", active: "bg-success-soft text-success", inactive: "bg-surface-soft text-ink-muted-on-soft" };

export function StatusBadge({ status }: { status: StaffUser["status"] }) {
  return <span className={`inline-block rounded-control px-2 py-1 text-caption ${statusStyles[status]}`}>{statusLabels[status]}</span>;
}

export function StaffDate({ value }: { value: string | null }) {
  return value ? <time dateTime={value}>{new Date(value).toLocaleDateString(undefined, { dateStyle: "short" })}</time> : <>—</>;
}

export function RoleNames({ roles }: Pick<StaffUser, "roles">) {
  if (!roles.length) return <>No roles</>;
  return <ul className="flex flex-wrap gap-2">{roles.map((role) => (
    <li key={role.id} className="rounded-control bg-surface-soft px-2 text-label">
      {role.name}{role.is_system && " · System"}
    </li>
  ))}</ul>;
}

type StaffProps = RoleOptions & { user: StaffUser };

/** The user's roles a picker may hold: never the Owner role (host commands only). */
const assignableIds = (user: StaffUser) => user.roles.filter((role) => !role.is_system).map((role) => role.id);
type LifecycleAction = Exclude<StaffAction, "assign">;

function Assignment({ user, ...options }: StaffProps) {
  // The role set these changes are made on and its version: as the panel opened, as last saved, or as a 409
  // stale_version sent it back.
  const [opened, setOpened] = useState(() => ({ roles: assignableIds(user), version: user.roles_version }));
  const [roles, setRoles] = useState(opened.roles);
  const [save, saving] = useSetUserRolesMutation();
  const error = saving.error;
  const roleErrors = fieldErrors(error).roles;

  async function saveRoles() {
    const result = await save({ id: user.id, version: opened.version, roles });
    if (result.data) {
      // the saved list becomes the new baseline (the form is not remounted, so a refusal stays on screen)
      setOpened({ roles: assignableIds(result.data), version: result.data.roles_version });
      setRoles(assignableIds(result.data));
      toast.success("Roles saved.");
      return;
    }
    const current = staleCurrent<StaffUser>(result.error);
    if (current) {
      // Changed by someone else meanwhile: nothing was saved. Replay this person's changes on the user's roles as they
      // are now, to review and save again (on the new version).
      setRoles(replayListEdits(assignableIds(current), opened.roles, roles));
      setOpened({ roles: assignableIds(current), version: current.roles_version });
    }
  }

  return (
    <fieldset disabled={saving.isLoading} className="space-y-3 border-t border-border pt-4">
      <StaffRolePicker {...options} value={roles} onChange={setRoles} errors={roleErrors} />
      <FormError message={error && !roleErrors?.length ? describeApiError(error) : undefined} />
      <Button onClick={saveRoles} disabled={sameMembers(roles, opened.roles)}>Save roles</Button>
    </fieldset>
  );
}

const lifecycle = {
  resend: { label: "Resend invitation", detail: "They will receive a new invitation email.", success: "Invitation resent." },
  cancel: { label: "Cancel invitation", detail: "Their invitation link stops working, and they can only come back through a new invitation.", success: "Invitation cancelled." },
  deactivate: { label: "Deactivate", detail: "They are signed out everywhere, their links and recovery codes stop working, and they can only come back through a new invitation.", success: "Staff user deactivated." },
  reinvite: { label: "Re-invite", detail: "Choose their roles for the new invitation.", success: "Invitation sent." },
};

function LifecycleForm({ user, action, close, ...options }: StaffProps & { action: LifecycleAction; close: () => void }) {
  const [roles, setRoles] = useState(() => assignableIds(user));
  const [resend, resendState] = useResendInvitationMutation();
  const [cancel, cancelState] = useCancelInvitationMutation();
  const [deactivate, deactivateState] = useDeactivateUserMutation();
  const [reinvite, reinviteState] = useReinviteUserMutation();
  const { error, isLoading } = { resend: resendState, cancel: cancelState, deactivate: deactivateState, reinvite: reinviteState }[action];
  const roleErrors = action === "reinvite" ? fieldErrors(error).roles : undefined;
  const { label, detail, success } = lifecycle[action];
  const name = user.name || user.email;
  const title = action === "resend" || action === "cancel" ? `${label} for ${name}?` : `${label} ${name}?`;

  async function confirm() {
    const requests = {
      resend: () => resend(user.id), cancel: () => cancel(user.id),
      deactivate: () => deactivate(user.id), reinvite: () => reinvite({ id: user.id, roles }),
    };
    const result = await requests[action]();
    if (result.data) {
      toast.success(success);
      close();
    }
  }

  return <>
    <AlertDialogTitle>{title}</AlertDialogTitle>
    <AlertDialogDescription>{detail}</AlertDialogDescription>
    <fieldset disabled={isLoading} className="mt-4 space-y-3">
      {action === "reinvite" && <StaffRolePicker {...options} value={roles} onChange={setRoles} errors={roleErrors} />}
      <FormError message={error && !roleErrors?.length ? describeApiError(error) : undefined} />
      <div className="flex flex-wrap justify-end gap-2">
        <AlertDialogCancel asChild><Button variant="secondary">Go back</Button></AlertDialogCancel>
        <Button variant={action === "deactivate" || action === "cancel" ? "danger" : "primary"} onClick={confirm}>{label}</Button>
      </div>
    </fieldset>
  </>;
}

function LifecycleDialog({ action, ...props }: StaffProps & { action: LifecycleAction }) {
  const [open, setOpen] = useState(false);
  return (
    <AlertDialog open={open} onOpenChange={setOpen}>
      <AlertDialogTrigger asChild><Button variant="secondary">{lifecycle[action].label}</Button></AlertDialogTrigger>
      <AlertDialogContent className="max-h-[90dvh] overflow-y-auto">
        <LifecycleForm {...props} action={action} close={() => setOpen(false)} />
      </AlertDialogContent>
    </AlertDialog>
  );
}

export function StaffDetails({ user, ...options }: StaffProps) {
  const me = useMe();
  const actions = availableActions(me, user);
  return (
    <div className="mt-5 space-y-5">
      <dl className="grid grid-cols-[auto_1fr] items-baseline gap-x-4 gap-y-3 text-label">
        <dt>Status</dt><dd><StatusBadge status={user.status} /></dd>
        <dt>Invited</dt><dd><StaffDate value={user.invited_at} /></dd>
        <dt>Activated</dt><dd><StaffDate value={user.activated_at} /></dd>
        <dt>Current roles</dt><dd><RoleNames roles={user.roles} /></dd>
      </dl>
      {user.roles.some((role) => role.is_system) && <p className="text-label text-ink-muted">Owners are managed with the host commands.</p>}
      {actions.includes("assign") && <Assignment key={user.id} user={user} {...options} />}
      <div className="flex flex-wrap gap-2">
        {actions.map((action) => action !== "assign" &&
          <LifecycleDialog key={action} action={action} user={user} {...options} />
        )}
      </div>
    </div>
  );
}
