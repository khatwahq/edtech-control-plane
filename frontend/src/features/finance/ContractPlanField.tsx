import { Link } from "react-router";

import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { QueryError } from "@/components/ui/query-error";
import { LabeledSelect } from "@/components/ui/select-field";

import type { PlanPackages } from "./planPackages";
import { useFinanceText } from "./text";

/** The plan's name as the contract keeps it, and the Settings package it was picked from (null: not from the list). */
export interface PlanChoice {
  plan: string;
  package: string | null;
}

const NO_PACKAGES = "There are no packages. Add one from the lists.";

/**
 * The plan a contract is for, picked from the packages in Settings; the contract keeps the name and the package. The plan
 * the newest version was recorded with stays offered when it is not in the list (renamed, archived, or typed before).
 * With no packages, or when they did not load, nothing can be typed instead: the field says so and the form cannot be
 * saved (`usePlanPackages`). Only someone who may not read packages types the name.
 */
export function ContractPlanField({ value, recorded, packages: { typed, packages, empty, off, error: failure, retry }, onChange, error }: {
  value: PlanChoice;
  /** What the newest version has; absent for a new contract. */
  recorded?: PlanChoice;
  packages: PlanPackages;
  onChange: (choice: PlanChoice) => void;
  error?: string;
}) {
  const { tx } = useFinanceText();
  const choose = (plan: string) => onChange({
    plan,
    package: plan === recorded?.plan ? recorded.package : packages.find((entry) => entry.name === plan)?.id ?? null,
  });

  if (typed) {
    return (
      <Field required label={tx("Plan")} hint={tx("Your role cannot read the packages, so the plan's name is typed.")} error={error}>
        <Input maxLength={100} value={value.plan} onChange={(event) => choose(event.target.value)} />
      </Field>
    );
  }
  // swap for the shared ManageListLink (features/lists) once the lists page is in main
  const link = (
    <Link to="/packages" target="_blank" className="w-fit text-[12px] text-t3 underline underline-offset-2 hover:text-t1">{tx(empty ? "Manage this list" : "Add a package in Settings")}</Link>
  );
  if (off === "none" || off === "failed") {
    return (
      <div role="group" aria-label={tx("Plan")} className="flex flex-col items-start gap-1.5">
        <Label asChild required><span>{tx("Plan")}</span></Label>
        <div className="flex w-full flex-wrap items-center justify-between gap-x-4 gap-y-1.5 rounded-lg border border-line bg-soft px-3 py-2.5 text-[13px] text-t2">
          {off === "failed" ? <QueryError compact title={tx("Could not load the packages.")} error={failure} retry={retry} /> : <><span role="status">{tx(NO_PACKAGES)}</span>{link}</>}
        </div>
        {/* it stays in the form, though nothing can be picked now */}
        {recorded?.plan && <p className="m-0 text-[12.5px] leading-[1.6] text-t2">{tx("The contract's plan: {plan}", { plan: recorded.plan })}</p>}
        <FormError message={error} />
      </div>
    );
  }
  const names = [...new Set([...packages.map((entry) => entry.name), recorded?.plan, value.plan])].filter((name): name is string => !!name);
  return (
    <div className="flex flex-col gap-1.5">
      <LabeledSelect required label={tx("Plan")} value={value.plan} onValueChange={choose} error={error}
        hint={tx(empty ? NO_PACKAGES : "The commercial name of what the client signed for.")}
        options={[
          ...(value.plan ? [] : [{ value: "", label: tx(off === "loading" ? "Loading packages…" : "Choose the plan"), disabled: true }]),
          ...names.map((name) => ({ value: name, label: `\u2068${name}\u2069` })),
        ]} />
      {link}
    </div>
  );
}
