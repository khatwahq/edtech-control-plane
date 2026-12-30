/**
 * Hands a file the server made to the browser (decision 56: data leaves through `POST /api/exports/` only, which asks for the
 * permission and a fresh code, and writes the audit log). The one place in the frontend that may start a download: the export
 * guard names it (backend/tests/guards/scanners.py, EXPORT_EXCEPTIONS). It never builds a file out of what a page holds.
 */
export async function saveServerFile(response: Response): Promise<void> {
  const name = /filename="([\w.-]+)"/.exec(response.headers.get("Content-Disposition") ?? "")?.[1];
  if (!name) throw new Error("The answer is not a file.");
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000); // the browser reads it after the click returns
}
