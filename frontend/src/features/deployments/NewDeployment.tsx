import { useState } from "react";

import { DeploymentsIcon } from "@/components/layout/boardIcons";
import { clientReaders, serverReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { QueryError } from "@/components/ui/query-error";
import { SelectField } from "@/components/ui/select-field";
import { Spinner } from "@/components/ui/spinner";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useClientOptions } from "@/features/finance/expenses/useExpenseData";
import { useGetClientQuery } from "@/features/fleet/fleetApi";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { DeployChoice, DeploySteps } from "./DeployDialog";
import { useGetClientDeploymentsQuery } from "./deploymentsApi";
import { permissionFor } from "./logic";

/**
 * "New deployment": the client first, then the same form as on the client's own page. Not here for a person who may not
 * deploy or may not see servers. `paused`: the releases are not known (loading, or they could not be read).
 */
export function NewDeployment({ paused, release, again }: { /** After one that did not work: its client and release are chosen already. */ again?: { client: string; release: string }; paused: boolean; /** Its row's button: this release is chosen already. */ release?: { id: string; tag: string } }) {
  const tx = useBoardText();
  const me = useMe();
  const [open, setOpen] = useState(false);
  const allowed = ["deploy.uat", "deploy.live"].some((key) => hasPermission(me, key))
    && [clientReaders, serverReaders].every((keys) => keys.some((key) => hasPermission(me, key)));
  if (!allowed) return null;
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        {again ? <Button size="compact" disabled={paused}>{tx("Try again · section")}</Button> : release ? <Button size="compact" variant="secondary" disabled={paused} aria-label={`${tx("Deploy · control")} ${release.tag}`}><DeploymentsIcon aria-hidden="true" strokeWidth={1.75} className="size-3" />{tx("Deploy · control")}</Button>
          : <Button disabled={paused}><DeploymentsIcon aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("New deployment")}</Button>}
      </DialogTrigger>
      {open && (
        <DialogContent size="form" className="max-h-[90vh] overflow-y-auto">
          <DialogHeader><DialogTitle>{tx("New deployment")}{release && <> · <bdi dir="ltr">{release.tag}</bdi></>}</DialogTitle></DialogHeader>
          <DeploySteps />
          <ChooseClient first={again?.client} release={release?.id ?? again?.release} onDone={() => setOpen(false)} />
        </DialogContent>
      )}
    </Dialog>
  );
}

function ChooseClient({ first = "", release, onDone }: { first?: string; release?: string; onDone: () => void }) {
  const tx = useBoardText();
  const me = useMe();
  const [client, setClient] = useState(first);
  const { clients } = useClientOptions();
  const mine = clients.filter((row) => row.status !== "archived" && hasPermission(me, permissionFor(row.stage)));
  return (
    <div className="grid gap-5">
      <Field label={tx("Client")}>
        <SelectField aria-label={tx("Client")} value={client} onValueChange={setClient}
          options={[{ value: "", label: tx("Choose a client"), disabled: true }, ...mine.map((row) => ({ value: row.id, label: row.name }))]} />
      </Field>
      {client && <ForClient key={client} id={client} release={release} onDone={onDone} />}
    </div>
  );
}

function ForClient({ id, release, onDone }: { id: string; release?: string; onDone: () => void }) {
  const tx = useBoardText();
  const client = useGetClientQuery(id);
  const deployments = useGetClientDeploymentsQuery(id);
  const failed = client.isError ? client : deployments.isError ? deployments : null;
  if (failed) return <QueryError title={tx("Could not load this client")} error={failed.error} retry={failed.refetch} />;
  if (!client.currentData) return <Spinner />;
  const releases = deployments.currentData?.eligible_releases;
  return (
    <>
      {release && releases && !releases.some((row) => row.id === release) && <p className="m-0 text-[13px] text-warn-text">{tx("This release cannot go to this client now. Choose another one, or another client.")}</p>}
      <DeployChoice client={client.currentData} release={release} releases={releases} warnings={deployments.currentData?.server_warnings} onDone={onDone} />
    </>
  );
}
