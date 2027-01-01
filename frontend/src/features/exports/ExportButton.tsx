import { toast } from "sonner";

import { ExportBoardIcon } from "@/components/layout/boardIcons";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { useT } from "@/i18n";
import type { ApiError } from "@/lib/api/errors";

import { type ExportDataset, type ExportFormat, useExportFileMutation, useGetExportDatasetsQuery } from "./exportsApi";

const AR: Record<string, string> = {
  "Export": "تصدير", "Excel file": "ملف Excel", "CSV file": "ملف CSV", "Your role cannot export this": "دورك ميسمحش بتصدير ده",
  "The file was saved.": "الملف اتحفظ.",
  "There are more than 10,000 rows. Choose a shorter period or a filter, then export again.": "فيه أكتر من 10,000 صف. اختار فترة أقصر أو فلتر، وصدّر تاني.",
  "Too many exports this hour. Try again later.": "صدّرت كتير الساعة دي. جرّب تاني بعدين.",
  "The code was not confirmed, so nothing was exported.": "الكود متأكدش، فمفيش حاجة اتصدّرت.",
  "The file could not be made. Try again.": "الملف متعملش. جرّب تاني.",
};
const REFUSED: Record<string, string> = {
  too_many_rows: "There are more than 10,000 rows. Choose a shorter period or a filter, then export again.",
  throttled: "Too many exports this hour. Try again later.",
  step_up_required: "The code was not confirmed, so nothing was exported.",
  permission_denied: "Your role cannot export this",
};

/**
 * The "Export" button of a page: the whole list behind it, as the server has it, in Excel or CSV, with headings in the
 * screen's language. `filters` are the page's own, so the file holds what the page shows.
 */
export function ExportButton({ dataset, filters = {}, disabled }: { dataset: ExportDataset; filters?: Record<string, string | undefined>; disabled?: boolean }) {
  const { language } = useT();
  const t = (en: string) => (language === "ar" ? AR[en] ?? en : en);
  const allowed = useGetExportDatasetsQuery();
  const [make, state] = useExportFileMutation();
  const may = Boolean(allowed.data?.results.some((row) => row.dataset === dataset));
  const refused = allowed.isSuccess && !may;

  async function run(format: ExportFormat) {
    const given = Object.fromEntries(Object.entries(filters).filter((pair): pair is [string, string] => Boolean(pair[1])));
    const result = await make({ dataset, format, language, filters: given });
    if (result.error) toast.error(t(REFUSED[(result.error as ApiError).code] ?? "The file could not be made. Try again."));
    else toast.success(t("The file was saved."));
  }

  const button = (
    <Button variant="secondary" disabled={disabled || !may} loading={state.isLoading}>
      <ExportBoardIcon aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{t("Export")}
    </Button>
  );
  if (!may || disabled) {
    if (!refused) return button;
    return <TooltipProvider delayDuration={150}><Tooltip content={t("Your role cannot export this")}><span tabIndex={0} className="inline-flex">{button}</span></Tooltip></TooltipProvider>;
  }
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>{button}</DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuItem onSelect={() => void run("xlsx")}>{t("Excel file")}</DropdownMenuItem>
        <DropdownMenuItem onSelect={() => void run("csv")}>{t("CSV file")}</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
