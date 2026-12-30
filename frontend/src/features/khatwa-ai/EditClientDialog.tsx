import { useId, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { cairoToday } from "@/lib/datetime";

import { amountDigits, minutes, parseAmount, parseMinutes } from "./format";
import { type AiClient, useAddAiPlanMutation, useSetAiRenewalDayMutation } from "./khatwaAiApi";
import { refusal, useAiText } from "./text";
import { FieldLabel, Modal, Picker, Problem, UnitInput } from "./ui";

/** Changes a client's subscription, its minutes every month and its renewal day. Whatever changed goes in one request, so one code is asked for. */
export function EditClientDialog({ row, onClose }: { row: AiClient; onClose: () => void }) {
  const { tx } = useAiText();
  const { plan } = row;
  const today = row.cycle_day ?? null;
  const [kind, setKind] = useState<"standard" | "custom">(plan.kind ?? "custom");
  const [price, setPrice] = useState(plan.price ? amountDigits(plan.price.amount_micro) : "");
  const [pool, setPool] = useState(plan.pool_ms === null ? "" : minutes(plan.pool_ms));
  const [day, setDay] = useState(today === null ? "" : String(today));
  const [problem, setProblem] = useState<string | null>(null);
  const [savePlan, planState] = useAddAiPlanMutation();
  const [saveDay, dayState] = useSetAiRenewalDayMutation();
  const field = useId();
  const typedDay = parseMinutes(day);
  const newDay = typedDay !== null && typedDay !== today ? typedDay : null;

  async function submit() {
    const micro = parseAmount(price);
    const every = parseMinutes(pool);
    if (kind === "custom" && micro === null) return setProblem("Write a price, like 30 or 30.50.");
    if (kind === "custom" && !every) return setProblem("Write whole minutes, above zero.");
    if (typedDay === null || (newDay !== null && newDay > 28)) return setProblem("From 1 to 28.");
    const client = row.client.id;
    const samePlan = kind === plan.kind && (kind === "standard" ? plan.is_current_standard !== false : micro === plan.price?.amount_micro && pool === (plan.pool_ms === null ? "" : minutes(plan.pool_ms)));
    if (samePlan && newDay === null) return setProblem("Nothing was changed.");
    setProblem(null);
    const extra = newDay === null ? {} : { cycle_day: newDay };
    const result = samePlan ? await saveDay({ client, cycle_day: newDay! })
      : await savePlan(kind === "standard" ? { client, starts_on: cairoToday(), kind, ...extra } : { client, starts_on: cairoToday(), kind, minutes: every!, price_micro: micro!, ...extra });
    if (result.error) return setProblem(refusal(result.error));
    toast.success(tx("Saved for {name}.", { name: row.client.name }));
    onClose();
  }

  return (
    <Modal open onClose={onClose} title={tx("Edit {name}", { name: row.client.name })} description={tx("The new minutes and price count from today. The monthly invoice follows the client's contract, so change the price there too.")}>
      <div className="flex flex-col gap-1.5"><FieldLabel>{tx("Subscription")}</FieldLabel><Picker label={tx("Subscription")} value={kind} onValueChange={(next) => setKind(next as typeof kind)} options={[{ value: "standard", label: tx("Teacher: $400 for 20,000 min") }, { value: "custom", label: tx("Custom") }]} /></div>
      <div className="grid grid-cols-2 gap-3">
        {kind === "custom" && <div className="flex flex-col gap-1.5"><FieldLabel htmlFor={`${field}-price`}>{tx("Price every month")}</FieldLabel><UnitInput id={`${field}-price`} inputMode="decimal" unit="USD" value={price} onChange={(event) => setPrice(event.target.value)} /></div>}
        {kind === "custom" && <div className="flex flex-col gap-1.5"><FieldLabel htmlFor={`${field}-pool`}>{tx("Minutes every month")}</FieldLabel><UnitInput id={`${field}-pool`} inputMode="numeric" unit={tx("min")} value={pool} onChange={(event) => setPool(event.target.value)} /></div>}
        <div className="flex flex-col gap-1.5"><FieldLabel htmlFor={`${field}-day`}>{tx("Renewal day")}</FieldLabel><UnitInput id={`${field}-day`} inputMode="numeric" unit="1–28" value={day} onChange={(event) => setDay(event.target.value)} /></div>
      </div>
      {newDay !== null && <p role="status" className="m-0 rounded-lg bg-warn-tint px-3.5 py-3 text-[12.5px] leading-[1.6] text-t2">{tx("A new renewal day starts a new month now: the used minutes go back to 0, and extra minutes approved this month no longer count.")}</p>}
      <Problem>{problem && tx(problem)}</Problem>
      <div className="flex justify-end gap-2">
        <Button variant="secondary" size="large" onClick={onClose}>{tx("Cancel")}</Button>
        <Button size="large" loading={planState.isLoading || dayState.isLoading} onClick={() => void submit()}>{tx("Save")}</Button>
      </div>
    </Modal>
  );
}
