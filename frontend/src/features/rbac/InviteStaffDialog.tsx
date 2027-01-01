import { useState, type FormEvent } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { PlusMark } from "@/features/finance/page/parts";
import { fieldErrors } from "@/lib/api/errorMessages";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { rbacErrorText } from "./errors";
import { useInviteUserMutation } from "./rbacApi";
import { StaffRolePicker, type RoleOptions } from "./StaffRolePicker";

function InviteForm({ onSent, ...options }: RoleOptions & { onSent: () => void }) {
  const fill = useFilledBoardText();
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [roles, setRoles] = useState<string[]>([]);
  const [invite, { error, isLoading }] = useInviteUserMutation();
  const fields = fieldErrors(error);
  const hasFieldError = [fields.email, fields.name, fields.roles].some((messages) => messages?.length);
  const say = (texts?: string[]) => texts?.map((text) => fill(text)).join(" ");

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (isLoading) return;
    const result = await invite({ email: email.trim(), name: name.trim(), roles });
    if (result.data) {
      toast.success(fill("Invitation sent to {email}.", { email: result.data.email }));
      onSent();
    }
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <fieldset disabled={isLoading} className="m-0 grid min-w-0 gap-4 border-0 p-0">
        <Field label={fill("Email")}><Input type="email" required maxLength={254} dir="ltr" className="rtl:text-end" value={email} onChange={(event) => setEmail(event.target.value)} /></Field>
        <FormError message={say(fields.email)} />
        <Field label={fill("Name (optional)")}><Input maxLength={150} dir="auto" value={name} onChange={(event) => setName(event.target.value)} /></Field>
        <FormError message={say(fields.name)} />
        <StaffRolePicker {...options} value={roles} onChange={setRoles} errors={fields.roles} />
      </fieldset>
      <FormError message={error && !hasFieldError ? rbacErrorText(error, fill) : undefined} />
      <DialogFooter><Button type="submit" loading={isLoading} disabled={!email.trim()}>{fill("Send invitation")}</Button></DialogFooter>
    </form>
  );
}

export function InviteStaffDialog(options: RoleOptions) {
  const fill = useFilledBoardText();
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild><Button type="button" size="compact"><PlusMark />{fill("Invite person")}</Button></DialogTrigger>
      <DialogContent size="form" className="max-h-[90vh] overflow-y-auto">
        <DialogHeader><DialogTitle>{fill("Invite person")}</DialogTitle></DialogHeader>
        <DialogDescription>{fill("They get an email with a link to choose a password and connect an authenticator app.")}</DialogDescription>
        <InviteForm {...options} onSent={() => setOpen(false)} />
      </DialogContent>
    </Dialog>
  );
}
