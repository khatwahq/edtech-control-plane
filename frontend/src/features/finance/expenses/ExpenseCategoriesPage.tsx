import { Edit2, Lock, Plus, Tags } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { TableSkeleton } from "@/components/ui/TableSkeleton";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { fieldErrors } from "@/lib/api/errorMessages";
import { cn } from "@/lib/utils";

import { expenseErrorKey, isStale } from "./codes";
import {
  EXPENSE_MANAGE, type ExpenseCategory, useCreateExpenseCategoryMutation, useGetExpenseCategoriesQuery, useUpdateExpenseCategoryMutation,
} from "./expensesApi";

/**
 * The expense categories in Settings (the Pipeline settings' list look): everyone who reads expenses sees them; holders of
 * finance.expenses.manage add one, rename it (English and Arabic) and switch it off or on again, each write after a fresh
 * confirmation (the base query asks for it). A category is never deleted: an archived one keeps its expenses, and is only
 * no longer offered when recording a new one.
 */
export function ExpenseCategoriesPage() {
  const me = useMe();
  const canManage = hasPermission(me, EXPENSE_MANAGE, "all");
  const query = useGetExpenseCategoriesQuery({});
  const rows = query.currentData?.results;

  return (
    <section className="space-y-6">
      <div className="flex items-center gap-3">
        <div className="p-2 bg-primary/10 rounded-lg"><Tags className="w-6 h-6 text-primary-text" aria-hidden="true" /></div>
        <div>
          <h1 className="text-2xl font-medium text-gray-800 dark:text-gray-100">Expense categories</h1>
          <p className="text-gray-600 dark:text-gray-300">What an expense is for: servers, video, AI and the rest. Each has an English and an Arabic name.</p>
        </div>
      </div>
      {!canManage && (
        <p role="note" className="flex items-center gap-2 rounded-lg border bg-gray-50 px-4 py-3 text-sm text-gray-600">
          <Lock className="h-4 w-4 flex-shrink-0" aria-hidden="true" />
          Read only. Changing the categories needs the permission to manage expenses.
        </p>
      )}
      <div className="flex items-center justify-between gap-4">
        <p className="text-sm text-gray-500">A category is never deleted. Archiving one keeps its expenses and stops it being offered for new ones.</p>
        {canManage && <CategoryDialog />}
      </div>
      {query.isError ? (
        <EmptyState icon={Tags} title="Could not load the categories" description={expenseErrorKey(query.error)}
          action={<Button type="button" variant="outline" onClick={() => void query.refetch()}>Try again</Button>} />
      ) : !rows ? <TableSkeleton label="Loading categories" /> : rows.length === 0 ? (
        <p className="py-8 text-center text-gray-500">No categories yet.</p>
      ) : (
        <ul aria-label="Expense categories" className="space-y-4">
          {rows.map((row, index) => <CategoryRow key={row.id} row={row} place={index + 1} canManage={canManage} />)}
        </ul>
      )}
    </section>
  );
}

function CategoryRow({ row, place, canManage }: { row: ExpenseCategory; place: number; canManage: boolean }) {
  const [update] = useUpdateExpenseCategoryMutation();
  return (
    <li data-category-row={row.slug}
      className={cn("bg-white dark:bg-gray-800 rounded-2xl shadow-sm p-4 sm:p-5 border border-gray-100 dark:border-gray-700 hover:shadow-md transition-all duration-300", !row.active && "bg-gray-50/80")}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3 sm:gap-4 flex-1 min-w-0">
          <div className="w-10 h-10 sm:w-12 sm:h-12 rounded-lg flex items-center justify-center flex-shrink-0 bg-gray-100 text-gray-700" aria-hidden="true">
            <span className="font-bold text-lg">{place}</span>
          </div>
          <div className="flex-1 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className={cn("text-base sm:text-lg font-semibold text-gray-800 dark:text-gray-200 break-words", !row.active && "text-gray-500")}>{row.name}</h3>
              <span dir="rtl" lang="ar" className="text-sm text-gray-600 dark:text-gray-300">{row.name_ar}</span>
              <span className="text-xs px-2 py-1 rounded-full bg-gray-100 dark:bg-gray-700 text-gray-600 dark:text-gray-400 font-mono">{row.slug}</span>
            </div>
            <div className="flex flex-wrap items-center gap-2 mt-2">
              {row.active
                ? <span className="text-xs px-2 py-1 rounded-full bg-green-100 dark:bg-green-900/30 text-green-600 dark:text-green-400">Active</span>
                : <span className="text-xs px-2 py-1 rounded-full bg-gray-200 dark:bg-gray-700 text-gray-600 dark:text-gray-300">Archived</span>}
            </div>
          </div>
        </div>
        {canManage && (
          <div className="flex items-center gap-2">
            <CategoryDialog row={row} />
            <ConfirmAction
              trigger={row.active ? "Archive" : "Restore"}
              title={`${row.active ? "Archive" : "Restore"} ${row.name}?`}
              description={row.active
                ? <><p>It is no longer offered when recording an expense or adding a vendor.</p><p>Expenses already in it keep it and still show it. Nothing is deleted.</p></>
                : <p>It is offered as a choice again.</p>}
              confirmLabel={row.active ? "Archive" : "Restore"}
              success={row.active ? `${row.name} archived.` : `${row.name} restored.`}
              danger={row.active}
              version={row.version}
              describe={expenseErrorKey}
              run={(version) => update({ id: row.id, active: !row.active, version })}
            />
          </div>
        )}
      </div>
    </li>
  );
}

/** Add a category, or rename one. An edit names its version: when someone changed it meanwhile the server refuses and the dialog says so. */
function CategoryDialog({ row: opened }: { row?: ExpenseCategory }) {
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
    toast.success(opened ? `${body.name} saved.` : `${body.name} added.`);
  }

  return (
    <Dialog open={open} onOpenChange={(next) => { if (next) { setName(opened?.name ?? ""); setNameAr(opened?.name_ar ?? ""); setError(null); } setOpen(next); }}>
      <DialogTrigger asChild>
        {opened
          ? <Button type="button" variant="outline" size="sm" className="h-8 w-8 p-0" aria-label={`Edit ${opened.name}`}><Edit2 size={14} aria-hidden="true" /></Button>
          : <Button type="button" className="flex items-center gap-2"><Plus size={18} aria-hidden="true" />Add category</Button>}
      </DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[600px]">
          <form onSubmit={(event) => void submit(event)} className="grid gap-4">
            <DialogHeader><DialogTitle>{opened ? `Edit ${opened.name}` : "Add a category"}</DialogTitle></DialogHeader>
            <DialogDescription>{opened ? `Its key, ${opened.slug}, stays the same.` : "The server gives it a key made from its name; the key never changes."}</DialogDescription>
            <Field label="Name in English"><Input value={name} maxLength={60} required onChange={(event) => setName(event.target.value)} /></Field>
            <Field label="Name in Arabic"><Input dir="rtl" lang="ar" value={nameAr} maxLength={60} onChange={(event) => setNameAr(event.target.value)} /></Field>
            <FormError message={fields.name?.join(" ") ?? fields.name_ar?.join(" ") ?? (error ? (isStale(error) ? "Someone else changed this meanwhile. Close and open it again." : expenseErrorKey(error)) : null)} />
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
              <Button type="submit" disabled={busy || !name.trim()}>{opened ? "Save" : "Add"}</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      )}
    </Dialog>
  );
}
