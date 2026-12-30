import { Tags } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { SettingsFrame } from "@/components/crm/SettingsFrame";
import { EXPENSE_CATEGORIES_PATH } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { QueryError } from "@/components/ui/query-error";
import { StatusBadge } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { EditButton, ItemList, ItemRow, ListPart, OfferSwitch } from "@/features/settings/ItemRows";
import { HINT } from "@/features/settings/parts";
import { useT } from "@/i18n";
import { fieldErrors } from "@/lib/api/errorMessages";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { PlusMark } from "../page/parts";
import { expenseErrorKey, isStale } from "./codes";
import {
  EXPENSE_MANAGE, type ExpenseCategory, useCreateExpenseCategoryMutation, useGetExpenseCategoriesQuery, useUpdateExpenseCategoryMutation,
} from "./expensesApi";
import { EmptyBlock, LoadingLine } from "./states";

/** A category's name in the reader's language, then the other one. */
function useNames() {
  const { language } = useT();
  return ({ name, name_ar: arabic }: Pick<ExpenseCategory, "name" | "name_ar">): [string, string] => (language === "ar" && arabic ? [arabic, name] : [name, arabic]);
}

/**
 * The expense categories, in Settings: everyone who reads expenses sees them; holders of finance.expenses.manage add one,
 * rename it (English and Arabic) and switch it off or on again, each write after a fresh confirmation. A category is
 * never deleted: one that is off keeps its expenses, and is only no longer offered for a new one.
 */
export function ExpenseCategoriesPage() {
  const fill = useFilledBoardText();
  const canManage = hasPermission(useMe(), EXPENSE_MANAGE, "all");
  const query = useGetExpenseCategoriesQuery({});
  const rows = query.currentData?.results;
  return (
    <SettingsFrame at={EXPENSE_CATEGORIES_PATH} list="categories" title={fill("Settings")}>
      <ListPart title={fill("Expense categories")} text={fill("What an expense is for. Each category has an English and an Arabic name.")} action={canManage && rows && <CategoryDialog />}>
        {query.isError && !rows ? <QueryError title={fill("Could not load the categories")} error={query.error} retry={query.refetch} />
          : !rows ? <LoadingLine>{fill("Loading")}</LoadingLine>
            : rows.length === 0 ? <EmptyBlock icon={Tags} title={fill("No categories yet")} text={fill("Add the first one to use it on expenses.")} />
              : <ItemList aria-label={fill("Expense categories")}>{rows.map((row, index) => <CategoryRow key={row.id} row={row} place={index + 1} canManage={canManage} />)}</ItemList>}
        {!canManage && <p role="note" className={HINT}>{fill("Read only. Changing the categories needs the permission to manage expenses.")}</p>}
      </ListPart>
    </SettingsFrame>
  );
}

function CategoryRow({ row, place, canManage }: { row: ExpenseCategory; place: number; canManage: boolean }) {
  const fill = useFilledBoardText();
  const [name, second] = useNames()(row);
  const [update] = useUpdateExpenseCategoryMutation();
  return (
    <ItemRow data-category-row={row.slug} place={place} name={name} off={!row.active}
      second={second && second !== name && <span dir="auto" className="min-w-0 break-words text-[13px] text-t3">{second}</span>}
      badges={!row.active && <StatusBadge>{fill("Off · section")}</StatusBadge>}
      actions={canManage && <>
        <CategoryDialog row={row} />
        <OfferSwitch name={name} active={row.active} version={row.version} describe={expenseErrorKey} run={(version, offered) => update({ id: row.id, active: offered, version })}
          offText="It is no longer offered for a new expense or vendor. Expenses that already have it keep it. Nothing is deleted." />
      </>} />
  );
}

/** Add a category, or rename one. An edit names its version: when someone changed it meanwhile the server refuses and the dialog says so. */
function CategoryDialog({ row: opened }: { row?: ExpenseCategory }) {
  const fill = useFilledBoardText();
  const names = useNames();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState(opened?.name ?? "");
  const [nameAr, setNameAr] = useState(opened?.name_ar ?? "");
  const [error, setError] = useState<unknown>(null);
  const [create, creating] = useCreateExpenseCategoryMutation();
  const [update, updating] = useUpdateExpenseCategoryMutation();
  const busy = creating.isLoading || updating.isLoading;
  const fields = fieldErrors(error);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setError(null);
    const body = { name: name.trim(), name_ar: nameAr.trim() };
    const result = opened ? await update({ id: opened.id, ...body, version: opened.version }) : await create(body);
    if (result.error) { setError(result.error); return; }
    setOpen(false);
    toast.success(fill(opened ? "{name} saved." : "{name} added.", { name: names(body)[0] }));
  }

  return (
    <Dialog open={open} onOpenChange={(next) => { if (next) { setName(opened?.name ?? ""); setNameAr(opened?.name_ar ?? ""); setError(null); } setOpen(next); }}>
      <DialogTrigger asChild>
        {opened ? <EditButton name={names(opened)[0]} /> : <Button type="button" size="compact"><PlusMark />{fill("Add category")}</Button>}
      </DialogTrigger>
      {open && (
        <DialogContent size="form">
          <form onSubmit={(event) => void submit(event)} className="grid gap-4">
            <DialogHeader><DialogTitle>{opened ? fill("Edit {name}", { name: names(opened)[0] }) : fill("Add a category")}</DialogTitle></DialogHeader>
            <DialogDescription>{fill(opened ? "The new name shows everywhere, on the expenses that already have it too." : "It is offered as soon as you add it.")}</DialogDescription>
            <Field label={fill("Name in English")} error={fields.name?.map((text) => fill(text)).join(" ")}><Input dir="ltr" value={name} maxLength={60} required onChange={(event) => setName(event.target.value)} /></Field>
            <Field label={fill("Name in Arabic")} error={fields.name_ar?.map((text) => fill(text)).join(" ")}><Input dir="rtl" lang="ar" value={nameAr} maxLength={60} onChange={(event) => setNameAr(event.target.value)} /></Field>
            <FormError message={error && !fields.name && !fields.name_ar ? fill(isStale(error) ? "Someone else changed this meanwhile. Close and open it again." : expenseErrorKey(error)) : null} />
            <DialogFooter>
              <Button type="button" variant="ghost" onClick={() => setOpen(false)}>{fill("Cancel")}</Button>
              <Button type="submit" loading={busy} disabled={!name.trim()}>{fill(opened ? "Save" : "Add")}</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      )}
    </Dialog>
  );
}
