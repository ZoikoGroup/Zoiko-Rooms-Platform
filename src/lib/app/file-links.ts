/**
 * Links to the person's own files on the API (agreement PDFs, decision records, evidence).
 *
 * In the Android app such a link can't simply be followed: a new window goes to the phone's
 * browser, where the person isn't signed in, and the WebView can't show a PDF. So the page
 * fetches the file with the person's sign-in and hands it to the app's save bridge
 * (a blob: download, which the app turns into Android's share sheet: open, save, send).
 */

/** True for a link to a file the API serves (under {apiBase}/api/). */
export function isApiFileLink(href: string, apiBase: string): boolean {
  const base = apiBase.replace(/\/+$/, "");
  if (!base || !href.startsWith(base + "/api/")) return false;
  return true;
}

const EXT_BY_TYPE: Record<string, string> = {
  "application/pdf": "pdf",
  "text/csv": "csv",
  "text/plain": "txt",
  "text/html": "html",
  "image/jpeg": "jpg",
  "image/png": "png",
  "image/webp": "webp",
  "application/json": "json",
};

/** A readable file name: the server's, else the link's download name, else one built from the path. */
export function fileNameFor(href: string, contentType: string, disposition: string | null, downloadAttr: string | null): string {
  const fromHeader = disposition?.match(/filename\*?=(?:UTF-8'')?"?([^";]+)"?/i)?.[1];
  if (fromHeader) return decodeURIComponent(fromHeader).trim();
  if (downloadAttr && downloadAttr.trim()) return downloadAttr.trim();
  const type = contentType.split(";")[0].trim().toLowerCase();
  const ext = EXT_BY_TYPE[type] ?? "bin";
  let path = "";
  try {
    path = new URL(href).pathname;
  } catch {
    path = href;
  }
  const words = path
    .split("/")
    .filter((p) => p && p !== "api" && p !== "users" && p !== "hosts" && p !== ext)
    .slice(-3)
    .join("-")
    .replace(/[^a-z0-9-]+/gi, "-")
    .replace(/-+/g, "-")
    .replace(/^-|-$/g, "")
    .toLowerCase();
  return `zoiko-rooms-${words || "file"}.${ext}`;
}
