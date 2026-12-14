"use client";

/**
 * Sharing a link from the app view.
 *
 * Inside the Android app the WebView has no navigator.share and may refuse the clipboard,
 * so the page first asks the app (ZoikoShell "shareLink" → Android's share sheet). In a
 * phone browser it uses the browser's share sheet. When neither is there (or an older app
 * doesn't answer), the caller shows its own panel with the link and a Copy button.
 */

interface ShellChannel {
  postMessage(message: string): void;
  addEventListener(type: "message", listener: (e: { data: string }) => void): void;
  removeEventListener(type: "message", listener: (e: { data: string }) => void): void;
}

export type ShareOutcome = "shared" | "fallback";

function askApp(channel: ShellChannel, title: string, url: string): Promise<boolean> {
  return new Promise((resolve) => {
    const done = (ok: boolean) => {
      channel.removeEventListener("message", onMessage);
      clearTimeout(timer);
      resolve(ok);
    };
    const onMessage = (e: { data: string }) => {
      try {
        if (JSON.parse(e.data)?.type === "shareLinkOk") done(true);
      } catch {
        /* other messages */
      }
    };
    // An app version without native sharing never answers.
    const timer = setTimeout(() => done(false), 900);
    channel.addEventListener("message", onMessage);
    channel.postMessage(JSON.stringify({ type: "shareLink", title, url }));
  });
}

export async function shareLink(title: string, url: string): Promise<ShareOutcome> {
  if (typeof window === "undefined") return "fallback";
  const channel = (window as unknown as { ZoikoShell?: ShellChannel }).ZoikoShell;
  if (channel && (await askApp(channel, title, url))) return "shared";
  if (typeof navigator.share === "function") {
    try {
      await navigator.share({ title, url });
      return "shared";
    } catch (e) {
      // Closing the share sheet is not a failure.
      if ((e as { name?: string })?.name === "AbortError") return "shared";
    }
  }
  return "fallback";
}

/** Copy text; falls back to the older copy command where the clipboard API is refused. */
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    try {
      const area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      const ok = document.execCommand("copy");
      area.remove();
      return ok;
    } catch {
      return false;
    }
  }
}
