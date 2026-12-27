import { api } from "@/lib/api/api";
import { saveServerFile } from "@/lib/exportFile";

/** The files of the Finance page's tabs (backend exports/datasets.py). */
export type ExportDataset = "contracts" | "invoices" | "payments" | "revenue_share" | "expenses" | "vendors" | "profit_and_loss";
export type ExportFormat = "xlsx" | "csv";

export interface ExportRequest { dataset: ExportDataset; format: ExportFormat; language: "en" | "ar"; filters: Record<string, string> }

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
      query: (body) => ({
        url: "exports/", method: "POST", body,
        responseHandler: async (response) => {
          if (!response.ok) return response.json();
          await saveServerFile(response);
          return null;
        },
      }),
      extraOptions: { silent: true },
    }),
  }),
});

export const { useGetExportDatasetsQuery, useExportFileMutation } = exportsApi;
