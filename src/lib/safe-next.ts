/**
 * Where to send someone after they sign in or create an account. Only same-site paths are followed (no open
 * redirect). A visitor who signs in or up to contact an external provider returns to their own search, so
 * `/find-a-room` is allowed WITH its query string (the city and filters live there); other pages must be
 * account pages.
 */
export function safeNextPath(next: string | null): string {
  if (!next || next.startsWith("//") || next.includes("://") || next.includes("\\")) return "/account";
  const sameSite = next === "/find-a-room" || next.startsWith("/find-a-room?") || next.startsWith("/account/");
  return sameSite ? next : "/account";
}

/** The return path for the current Find a Room search, with a marker that tells the page to pick up the
 *  visitor's saved interest as soon as they are signed in. The query part is encoded so it survives as one value. */
export function findARoomReturn(search: string): string {
  const params = new URLSearchParams(search);
  params.set("resume", "interest");
  return `/find-a-room${encodeURIComponent(`?${params.toString()}`)}`;
}
