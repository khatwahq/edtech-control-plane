import { useEffect, useState } from "react";
import { Link } from "react-router";

import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { LabeledSelect } from "@/components/ui/select-field";
import { packageManagers } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useGetPackagesQuery } from "@/features/packages/packagesApi";

import { useFinanceText } from "./text";

/** The plan's name as the contract keeps it, and the Settings package it was picked from (null: not from the list). */
export interface PlanChoice {
  plan: string;
  package: string | null;
}

/**
 * The plan a contract is for, picked from the packages in Settings; the contract keeps the name and the package. The plan
 * the newest version was recorded with stays offered when it is not in the list (renamed, archived, or typed before).
 * Nothing new is typed while the list can be read. It is typed, and the form says why, where there is nothing to pick:
 * this person may not read packages, the list did not load, or it is empty. When the list arrives after all, the field
 * waits until the person leaves it; what was typed is then the package of that name, or is asked for again.
 */
export function ContractPlanField({ value, recorded, onChange, error }: {
  value: PlanChoice;
  /** What the newest version has; absent for a new contract. */
  recorded?: PlanChoice;
  onChange: (choice: PlanChoice) => void;
  error?: string;
}) {
  const { tx } = useFinanceText();
  const me = useMe();
  const allowed = packageManagers.some((key) => hasPermission(me, key));
  // read again when the form opens and when the person comes back from Settings, so a package just added is offered
  const list = useGetPackagesQuery("false", { skip: !allowed, refetchOnFocus: true, refetchOnMountOrArgChange: true });
  const packages = list.currentData?.results ?? [];
  const choose = (plan: string) => onChange({
    plan,
    package: plan === recorded?.plan ? recorded.package : packages.find((entry) => entry.name === plan)?.id ?? null,
  });
  const [typing, setTyping] = useState(false);
  const [typed, setTyped] = useState<string | null>(null);
  const listed = allowed && packages.length > 0;
  // typed in this field, and neither a package picked from the list nor the plan the contract already had. A plan that came
  // with the contract is never loose, also when someone else recorded another one meanwhile
  const loose = value.plan !== "" && value.plan === typed && !value.package && value.plan !== recorded?.plan;
  useEffect(() => {
    if (!listed || typing || !loose) return;
    const same = packages.find((entry) => entry.name === value.plan.trim());
    onChange(same ? { plan: same.name, package: same.id } : { plan: "", package: null });
  });
  const link = allowed && (
    <Link to="/packages" target="_blank" className="w-fit text-[12px] text-t3 underline underline-offset-2 hover:text-t1">{tx("Add a package in Settings")}</Link>
  );

  if (typing || !allowed || (list.currentData ? !packages.length : list.isError || loose)) {
    const why = !allowed ? "Your role cannot read the packages, so the plan's name is typed."
      : listed ? "The packages can be read now: leave this field to pick one."
      : list.currentData ? "There are no packages in Settings yet, so the plan's name is typed."
        : "The packages could not be loaded, so the plan's name is typed.";
    return (
      <div className="flex flex-col gap-1.5">
        <Field required label={tx("Plan")} hint={tx(why)} error={error}>
          <Input maxLength={100} value={value.plan} // switching to another window is not leaving the field: it stays the active one
            onBlur={(event) => { if (document.activeElement !== event.target) setTyping(false); }}
            onChange={(event) => { setTyping(true); setTyped(event.target.value); choose(event.target.value); }}
            // Enter would record the typed name although there is a list to pick from
            onKeyDown={(event) => { if (event.key === "Enter" && listed) { event.preventDefault(); setTyping(false); } }} />
        </Field>
        {link}
      </div>
    );
  }
  const names = [...new Set([...packages.map((entry) => entry.name), recorded?.plan, loose ? "" : value.plan])].filter((name): name is string => !!name);
  return (
    <div className="flex flex-col gap-1.5">
      <LabeledSelect required label={tx("Plan")} value={loose ? "" : value.plan} onValueChange={choose} error={error}
        hint={tx("The commercial name of what the client signed for.")}
        options={[
          ...(value.plan && !loose ? [] : [{ value: "", label: tx(list.currentData ? "Choose the plan" : "Loading packages…"), disabled: true }]),
          ...names.map((name) => ({ value: name, label: `\u2068${name}\u2069` })),
        ]} />
      {link}
    </div>
  );
}
