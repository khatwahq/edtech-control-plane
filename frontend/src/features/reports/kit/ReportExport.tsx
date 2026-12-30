import { toast } from "sonner";

import { ExportBoardIcon } from "@/components/layout/boardIcons";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { useExportReportMutation } from "@/features/exports/exportsApi";
import { useT } from "@/i18n";
import type { ApiError } from "@/lib/api/errors";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { type ReportParams, useGetReportLibraryQuery } from "../reportsApi";
import { whyNot } from "../words";

/** Why a file was not made, by the server's code. */
const REFUSED: Record<string, string> = {
  throttled: "Too many exports this hour. Try again later.",
  step_up_required: "The code was not confirmed, so nothing was exported.",
  permission_denied: "Your role cannot export this report.",
  report_not_ready: "This report has no numbers yet.",
  invalid: "The days or the client of this page are not right, so nothing was exported.",
};

/**
 * One report as the server's file, of the days and the client that `params` say and in the reader's language. It asks for a fresh code, and
 * every attempt is in the audit log. Off, with the reason, when the server says that this reader may not.
 */
export function ReportExport({ report, params, name, small }: { report: string; params: ReportParams; name?: string; small?: boolean }) {
  const tx = useBoardText();
  const { language } = useT();
  const library = useGetReportLibraryQuery();
  const [make, state] = useExportReportMutation();
  const row = library.data?.results.find((one) => one.report === report);
  const why = row ? whyNot(row) : library.isError ? "We could not ask what you may export." : library.isSuccess ? "Your role cannot export this report." : null;

  async function run() {
    const result = await make({ ...params, report, language });
    if (result.error) toast.error(tx(REFUSED[(result.error as ApiError).code] ?? "The file could not be made. Try again."));
    else {
      toast.success(tx("The file was saved."));
      void library.refetch(); // its "last exported" is now
    }
  }

  const button = (
    <Button variant="secondary" size="compact" className={small ? "h-6 px-[9px] text-[12px]!" : "h-7 px-3 text-[12.5px]!"} aria-label={name ? `${tx("Export")}: ${name}` : undefined}
      disabled={!row || why !== null} loading={state.isLoading} onClick={() => void run()}>
      {!state.isLoading && <ExportBoardIcon aria-hidden="true" strokeWidth={1.75} className="size-3.5" />}{small ? "Excel" : tx("Export")}
    </Button>
  );
  if (!why) return button;
  return <TooltipProvider delayDuration={150}><Tooltip content={tx(why)}><span tabIndex={0} className={cn("inline-flex", small && "w-fit")}>{button}</span></Tooltip></TooltipProvider>;
}
