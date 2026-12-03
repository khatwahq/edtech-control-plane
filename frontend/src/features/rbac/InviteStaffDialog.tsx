import { useState, type FormEvent } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError, Input } from "@/components/ui/input";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";

import { useInviteUserMutation } from "./rbacApi";
import { StaffRolePicker, type RoleOptions } from "./StaffRolePicker";

function InviteForm({ onSent, ...options }: RoleOptions & { onSent: () => void }) {
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [roles, setRoles] = useState<string[]>([]);
  const [invite, { error, isLoading }] = useInviteUserMutation();
  const fields = fieldErrors(error);
  const hasFieldError = [fields.email, fields.name, fields.roles].some((messages) => messages?.length);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const result = await invite({ email: email.trim(), name: name.trim(), roles });
    if (result.data) {
      toast.success(`Invitation sent to ${result.data.email}.`);
      onSent();
    }
  }

  return (
    <form onSubmit={submit} className="mt-5 space-y-4">
      <fieldset disabled={isLoading} className="space-y-4">
        <Field label="Email"><Input type="email" required maxLength={254} value={email} onChange={(event) => setEmail(event.target.value)} /></Field>
        <FormError message={fields.email?.join(" ")} />
        <Field label="Name (optional)"><Input maxLength={150} value={name} onChange={(event) => setName(event.target.value)} /></Field>
        <FormError message={fields.name?.join(" ")} />
        <StaffRolePicker {...options} value={roles} onChange={setRoles} errors={fields.roles} />
      </fieldset>
      <FormError message={error && !hasFieldError ? describeApiError(error) : undefined} />
      <Button type="submit" disabled={isLoading}>Send invitation</Button>
    </form>
  );
}

export function InviteStaffDialog(options: RoleOptions) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild><Button>Invite</Button></DialogTrigger>
      <DialogContent className="max-h-[90dvh] overflow-y-auto">
        <DialogTitle>Invite staff</DialogTitle>
        <DialogDescription>Send an invitation by email.</DialogDescription>
        <InviteForm {...options} onSent={() => setOpen(false)} />
      </DialogContent>
    </Dialog>
  );
}
