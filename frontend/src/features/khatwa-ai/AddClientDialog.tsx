import { useId, useState } from "react";
import { toast } from "sonner";

import { clientReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useGetClientsQuery } from "@/features/fleet/fleetApi";
import { cairoToday } from "@/lib/datetime";

import { parseAmount, parseMinutes } from "./format";
import { type AiClient, useAddAiClientMutation, useAddAiPlanMutation } from "./khatwaAiApi";
import { refusal, useAiText } from "./text";
import { FieldLabel, Modal, Picker, Problem, ReadState, UnitInput } from "./ui";

/** Sets a client up on the service and records its subscription. A client that is set up but has no subscription yet is offered too. */
export function AddClientDialog({ clients: rows, onClose }: { clients: AiClient[]; onClose: () => void }) {
  const { tx } = useAiText();
  const me = useMe();
  const reads = clientReaders.some((key) => hasPermission(me, key));
  const clients = useGetClientsQuery({ search: "", stage: "", status: "", support_policy: "", kind: "", page: 1, page_size: 200 }, { skip: !reads });
  const [add, state] = useAddAiClientMutation();
  const [addPlan, planState] = useAddAiPlanMutation();
  const [kind, setKind] = useState<"standard" | "custom">("standard");
  const [price, setPrice] = useState("");
  const [client, setClient] = useState("");
  const [pool, setPool] = useState("20,000");
  const [day, setDay] = useState("1");
  const [problem, setProblem] = useState<string | null>(null);
  const field = useId();
  const options = (clients.data?.results ?? []).filter((row) => !rows.some((known) => known.client.id === row.id && known.plan.kind !== null)).map((row) => ({ value: row.id, label: row.name }));

  // already on the service, only its subscription is missing
  const [linkedNow, setLinkedNow] = useState("");
  const linked = client !== "" && (client === linkedNow || rows.some((known) => known.client.id === client));

  async function submit() {
    const minutes = kind === "standard" ? 20_000 : parseMinutes(pool);
    const micro = parseAmount(price);
    const renewal = parseMinutes(day);
    if (!client) return setProblem("Choose a client");
    if (!minutes) return setProblem("Write whole minutes, above zero.");
    if (kind === "custom" && micro === null) return setProblem("Write a price, like 30 or 30.50.");
    if (!linked && (!renewal || renewal > 28)) return setProblem("From 1 to 28.");
    setProblem(null);
    if (!linked) {
      const result = await add({ client, pool_minutes: minutes, cycle_day: renewal! });
      if (result.error) return setProblem(refusal(result.error));
      setLinkedNow(client);
    }
    const starts_on = cairoToday();
    const plan = await addPlan(kind === "standard" ? { client, starts_on, kind } : { client, starts_on, kind, minutes, price_micro: micro! });
    if (plan.error) return setProblem(linked ? refusal(plan.error) : "The client was set up, but the subscription was not saved. Add it from here again.");
    toast.success(tx("Client added."));
    onClose();
  }

  return (
    <Modal open onClose={onClose} title={tx("Add client")} description={tx("Set a client up on the AI Speaking Reviewer.")}>
      {!reads ? <p className="m-0 text-[13px] text-t2">{tx("You need permission to see clients for this.")}</p>
        : !clients.data ? <ReadState error={clients.error} retry={() => void clients.refetch()} />
          : options.length === 0 ? <p className="m-0 text-[13px] text-t2">{tx("Every client is already set up.")}</p> : (
            <>
              <div className="flex flex-col gap-1.5"><FieldLabel>{tx("Client")}</FieldLabel><Picker label={tx("Client")} value={client} onValueChange={setClient} options={options} placeholder={tx("Choose a client")} /></div>
              <div className="flex flex-col gap-1.5"><FieldLabel>{tx("Subscription")}</FieldLabel><Picker label={tx("Subscription")} value={kind} onValueChange={(next) => setKind(next as typeof kind)} options={[{ value: "standard", label: tx("Teacher: $400 for 20,000 min") }, { value: "custom", label: tx("Custom") }]} /></div>
              <div className="grid grid-cols-2 gap-3">
                {kind === "custom" && <div className="flex flex-col gap-1.5"><FieldLabel htmlFor={`${field}-price`}>{tx("Price every month")}</FieldLabel><UnitInput id={`${field}-price`} inputMode="decimal" unit="USD" value={price} onChange={(event) => setPrice(event.target.value)} /></div>}
                {kind === "custom" && <div className="flex flex-col gap-1.5"><FieldLabel htmlFor={`${field}-pool`}>{tx("Minutes every month")}</FieldLabel><UnitInput id={`${field}-pool`} inputMode="numeric" unit={tx("min")} value={pool} onChange={(event) => setPool(event.target.value)} /></div>}
                {!linked && <div className="flex flex-col gap-1.5"><FieldLabel htmlFor={`${field}-day`}>{tx("Renewal day")}</FieldLabel><UnitInput id={`${field}-day`} inputMode="numeric" unit="1–28" value={day} onChange={(event) => setDay(event.target.value)} /></div>}
              </div>
            </>
          )}
      <Problem>{problem && tx(problem)}</Problem>
      <div className="flex justify-end gap-2">
        <Button variant="secondary" size="large" onClick={onClose}>{tx("Cancel")}</Button>
        {options.length > 0 && <Button size="large" loading={state.isLoading || planState.isLoading} onClick={() => void submit()}>{tx("Add client")}</Button>}
      </div>
    </Modal>
  );
}
