import { api } from "@/lib/api/api";
import { saveServerFile } from "@/lib/exportFile";

/** The files of the Finance page's tabs (backend exports/datasets.py). */
export type ExportDataset = "contracts" | "invoices" | "payments" | "revenue_share" | "expenses" | "vendors" | "profit_and_loss";
export type ExportFormat = "xlsx" | "csv";

export interface ExportRequest { dataset: ExportDataset; format: ExportFormat; language: "en" | "ar"; filters: Record<string, string> }

/** A report of the Reports section as a file (docs/design/reports.md §9), of the page's own period and client. */
export interface ReportFileRequest { report: string; language: "en" | "ar"; period?: string; from?: string; to?: string; client?: string }

/** Saves the server's file; a refusal is read as JSON. */
const save = async (response: Response) => {
  if (!response.ok) return response.json();
  await saveServerFile(response);
  return null;
};

export const exportsApi = api.injectEndpoints({
  endpoints: (build) => ({
    /** What this person may export now: each export needs its own permission and the page's. */
    getExportDatasets: build.query<{ results: { dataset: string; formats: string[] }[] }, void>({
      query: () => "exports/datasets/",
      providesTags: ["Me"],
      extraOptions: { silent: true },
    }),
    /** Asks for a fresh code (`exports.create`), then saves the file. The file itself never enters the store. */
    exportFile: build.mutation<null, ExportRequest>({
      query: (body) => ({ url: "exports/", method: "POST", body, responseHandler: save }),
      extraOptions: { silent: true },
    }),
    /** As `exportFile`, for one report: the same step-up, budget and audit. */
    exportReport: build.mutation<null, ReportFileRequest>({
      query: (body) => ({ url: "reports/library/", method: "POST", body, responseHandler: save }),
      extraOptions: { silent: true },
    }),
  }),
});

export const { useGetExportDatasetsQuery, useExportFileMutation, useExportReportMutation } = exportsApi;
