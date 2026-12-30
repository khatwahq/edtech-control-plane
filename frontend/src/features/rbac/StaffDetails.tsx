import { type ReactNode, useState } from "react";
import { toast } from "sonner";

import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { type BadgeTone, StatusBadge } from "@/components/ui/status-badge";
import { useMe } from "@/features/auth/useMe";
import { useT } from "@/i18n";
import { fieldErrors } from "@/lib/api/errorMessages";
import { formatInstantDayIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { rbacErrorText } from "./errors";
import { replayListEdits, sameMembers } from "./merge";
import { type StaffUser, staleCurrent, useCancelInvitationMutation, useDeactivateUserMutation, useReinviteUserMutation, useResendInvitationMutation, useSetUserRolesMutation } from "./rbacApi";
import { availableActions } from "./staffActions";
import { StaffRolePicker, type RoleOptions } from "./StaffRolePicker";
import { LIFECYCLE, type LifecycleAction, useRoleNames } from "./staffWords";

const STATUS: Record<StaffUser["status"], { label: string; tone: BadgeTone }> = {
  invited: { label: "Invited · state", tone: "neutral" },
  active: { label: "Active · state", tone: "ok" },
  inactive: { label: "Stopped · state", tone: "bad" },
};

export function PersonStatus({ status }: { status: StaffUser["status"] }) {
  const fill = useFilledBoardText();
  const { label, tone } = STATUS[status];
  return <StatusBadge tone={tone} dot={status === "active"}>{fill(label)}</StatusBadge>;
}

type StaffProps = RoleOptions & { user: StaffUser };

/** The user's roles a picker may hold: never the Owner role (host commands only). */
const assignableIds = (user: StaffUser) => user.roles.filter((role) => !role.is_system).map((role) => role.id);

function Assignment({ user, ...options }: StaffProps) {
  // The role set these changes are made on and its version: as the panel opened, as last saved, or as a 409
  // stale_version sent it back.
  const [opened, setOpened] = useState(() => ({ roles: assignableIds(user), version: user.roles_version }));
  const [roles, setRoles] = useState(opened.roles);
  const [save, saving] = useSetUserRolesMutation();
  const fill = useFilledBoardText();
  const error = saving.error;
  const roleErrors = fieldErrors(error).roles;

  async function saveRoles() {
    const result = await save({ id: user.id, version: opened.version, roles });
    if (result.data) {
      // the saved list becomes the new baseline (the form is not remounted, so a refusal stays on screen)
      setOpened({ roles: assignableIds(result.data), version: result.data.roles_version });
      setRoles(assignableIds(result.data));
      toast.success(fill("Roles saved."));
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
    <fieldset disabled={saving.isLoading} className="m-0 grid min-w-0 gap-3 border-0 border-t border-line p-0 pt-5">
      <StaffRolePicker {...options} value={roles} onChange={setRoles} errors={roleErrors} />
      <FormError message={error && !roleErrors?.length ? rbacErrorText(error, fill) : undefined} />
      <Button className="w-fit" loading={saving.isLoading} onClick={saveRoles} disabled={sameMembers(roles, opened.roles)}>{fill("Save roles")}</Button>
    </fieldset>
  );
}

/** The question before an invitation is sent again or cancelled, an account is stopped, or someone is invited back. */
export function LifecycleDialog({ user, action, onClose, ...options }: StaffProps & { action: LifecycleAction; onClose: () => void }) {
  const fill = useFilledBoardText();
  const [roles, setRoles] = useState(() => assignableIds(user));
  const [resend, resendState] = useResendInvitationMutation();
  const [cancel, cancelState] = useCancelInvitationMutation();
  const [deactivate, deactivateState] = useDeactivateUserMutation();
  const [reinvite, reinviteState] = useReinviteUserMutation();
  const { error, isLoading } = { resend: resendState, cancel: cancelState, deactivate: deactivateState, reinvite: reinviteState }[action];
  const roleErrors = action === "reinvite" ? fieldErrors(error).roles : undefined;
  const { label, title, detail, success } = LIFECYCLE[action];

  async function confirm() {
    const requests = {
      resend: () => resend(user.id), cancel: () => cancel(user.id),
      deactivate: () => deactivate(user.id), reinvite: () => reinvite({ id: user.id, roles }),
    };
    const result = await requests[action]();
    if (result.data) {
      toast.success(fill(success));
      onClose();
    }
  }

  return (
    <AlertDialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <AlertDialogContent className="max-h-[90dvh] overflow-y-auto">
        <AlertDialogTitle>{fill(title, { name: user.name || user.email })}</AlertDialogTitle>
        <AlertDialogDescription>{fill(detail)}</AlertDialogDescription>
        {action === "reinvite" && <fieldset disabled={isLoading} className="m-0 min-w-0 border-0 p-0"><StaffRolePicker {...options} value={roles} onChange={setRoles} errors={roleErrors} /></fieldset>}
        <FormError message={error && !roleErrors?.length ? rbacErrorText(error, fill) : undefined} />
        <AlertDialogFooter>
          <AlertDialogCancel asChild><Button variant="ghost">{fill("Go back")}</Button></AlertDialogCancel>
          <Button loading={isLoading} variant={action === "deactivate" || action === "cancel" ? "dangerConfirm" : "default"} onClick={confirm}>{fill(label)}</Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

function Fact({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="grid min-h-[39px] grid-cols-[116px_minmax(0,1fr)] items-center gap-3 border-b border-line py-2 last:border-0">
      <dt className="text-[13px] text-t3">{term}</dt>
      <dd className="m-0 min-w-0 text-[13.5px] font-medium text-t1">{children}</dd>
    </div>
  );
}

export function StaffDetails({ user, onAct, ...options }: StaffProps & { onAct: (action: LifecycleAction) => void }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const names = useRoleNames();
  const actions = availableActions(useMe(), user);
  const day = (value: string | null) => (value ? <time dateTime={value}>{formatInstantDayIn(value, language)}</time> : "—");
  return (
    <div className="grid gap-5">
      <dl className="m-0 flex flex-col">
        <Fact term={fill("Status")}><PersonStatus status={user.status} /></Fact>
        <Fact term={fill("Roles")}><span dir="auto" className="block w-fit max-w-full">{names(user.roles)}</span></Fact>
        <Fact term={fill("Invited on")}>{day(user.invited_at)}</Fact>
        <Fact term={fill("First sign-in")}>{day(user.activated_at)}</Fact>
      </dl>
      {user.roles.some((role) => role.is_system) && <p className="m-0 text-[13px] leading-[1.65] text-t2">{fill("Owners are added and removed only on the panel's own server, not from here.")}</p>}
      {actions.includes("assign") && <Assignment key={user.id} user={user} {...options} />}
      <div className="flex flex-wrap gap-2">
        {actions.map((action) => action !== "assign" && <Button key={action} variant={action === "deactivate" || action === "cancel" ? "danger" : "secondary"} onClick={() => onAct(action)}>{fill(LIFECYCLE[action].label)}</Button>)}
      </div>
    </div>
  );
}
