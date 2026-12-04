import { useId, useState } from "react";
import { FaFilter } from "react-icons/fa";
import { Badge } from "../ui/badge";
import { Button } from "../ui/button";
import { DatePicker } from "../ui/date-picker";
import { Input } from "../ui/input";
import { Label } from "../ui/label";
import { Sheet, SheetContent, SheetFooter, SheetHeader, SheetTitle, SheetTrigger } from "../ui/sheet";
import { Skeleton } from "../ui/skeleton";
import { DateRangePicker } from "./DateRangePicker";
import { FilterCategory } from "./FilterCategory";
import { FilterSelect } from "./FilterSelect";

/** A drawer field: a select (the CRM's FilterSelect), a text input, or the CRM's date picker. */
export type FilterField<K extends string> =
  | { name: K; label: string; placeholder: string; options: [string, string][]; kind?: "select" }
  | { name: K; label: string; placeholder?: string; kind: "text" | "date" }
  | { name: K; to: K; label: string; kind: "daterange" };

export interface FilterGroup<K extends string> {
  title: string;
  fields: FilterField<K>[];
}

function TextFilter({ label, type, placeholder, value, onChange }: {
  label: string; type: "text" | "date"; placeholder?: string; value: string; onChange: (value: string) => void;
}) {
  const id = useId();
  return (
    <div className="space-y-2 mb-2">
      <Label htmlFor={id}>{label}</Label>
      {type === "date"
        ? <DatePicker id={id} placeholder={placeholder} value={value} onChange={onChange} />
        : <Input id={id} placeholder={placeholder} maxLength={100} value={value} onChange={(event) => onChange(event.target.value)} />}
    </div>
  );
}

export function FilterDrawer<K extends string>({ groups, values, onApply, count, triggerHeight = "h-10" }: {
  groups: FilterGroup<K>[];
  values: Record<K, string>;
  onApply: (draft: Partial<Record<K, string>>) => void;
  count?: number;
  /** The Filter button's height: h-10 in a list toolbar, h-12 beside the CRM's filter selects. */
  triggerHeight?: "h-10" | "h-12";
}) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(values);
  const fields = groups.flatMap((group) => group.fields);
  const active = fields.filter((field) => values[field.name] || ("to" in field && values[field.to])).length;
  /**
   * Only the drawer's own fields go back to the page. `values` also carries the page's other filters (the search) as
   * a render saw them, which can be older than the URL: sending them would undo a search typed just before.
   */
  function ownFields(all: Record<K, string>) {
    const names = fields.flatMap((field) => ("to" in field && field.to ? [field.name, field.to] : [field.name]));
    return Object.fromEntries(names.map((name) => [name, all[name] ?? ""])) as Partial<Record<K, string>>;
  }

  return (
    <Sheet open={open} onOpenChange={(next) => {
      if (next) setDraft(values);
      setOpen(next);
    }}>
      <div className="flex items-center space-x-2">
        <SheetTrigger asChild>
          <Button className={`relative space-x-2 ${triggerHeight}`} aria-label={active ? `Filter, ${active} active` : "Filter"}>
            <FaFilter className="w-4 h-4" />
            <span>Filter</span>
            {active > 0 && <Badge variant="gold" className="absolute -top-2 -right-2">{active}</Badge>}
          </Button>
        </SheetTrigger>
        {active > 0 && <div className="capitalize flex items-center space-x-2">
          <span>Results: </span>{count ?? <Skeleton className="h-4 w-4" />}
        </div>}
      </div>
      <SheetContent className="max-h-[100vh] w-full sm:max-w-md" aria-describedby={undefined}
        onEscapeKeyDown={(event) => {
          // Let the focused filter clear its draft value before the sheet handles Escape.
          if (event.target instanceof Element && event.target.closest('[role="combobox"]')) event.preventDefault();
        }}>
        <SheetHeader className="mb-4"><SheetTitle>Filter</SheetTitle></SheetHeader>
        <div id="filterLeads" className="max-h-[80vh] overflow-y-auto pr-1">
          {groups.map(({ title, fields }) => (
            <FilterCategory key={title} title={title}>
              {fields.map((field) => {
                const change = (value: string) => setDraft((previous) => ({ ...previous, [field.name]: value }));
                if (field.kind === "daterange") {
                  return <DateRangePicker key={field.name} label={field.label} from={draft[field.name]} to={draft[field.to]}
                    onSelect={(from, to) => setDraft((previous) => ({ ...previous, [field.name]: from, [field.to]: to }))} />;
                }
                return !("options" in field)
                  ? <TextFilter key={field.name} label={field.label} type={field.kind} placeholder={field.placeholder}
                    value={draft[field.name]} onChange={change} />
                  : <FilterSelect key={field.name} label={field.label} placeholder={field.placeholder} options={field.options}
                    value={draft[field.name]} onValueChange={change} />;
              })}
            </FilterCategory>
          ))}
        </div>
        <SheetFooter className="mt-5 gap-2 sm:space-x-2">
          <Button variant="outline" onClick={() => {
            const reset = { ...draft };
            for (const field of fields) {
              reset[field.name] = "";
              if ("to" in field) reset[field.to] = "";
            }
            setDraft(reset);
          }} className="flex-1">Reset</Button>
          <Button onClick={() => { onApply(ownFields(draft)); setOpen(false); }} className="flex-1">Apply Filters</Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  );
}
