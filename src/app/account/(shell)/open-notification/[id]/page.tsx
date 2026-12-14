"use client";

import { use, useEffect } from "react";
import { useRouter } from "next/navigation";
import { AppLoading } from "@/components/app/ui";
import { USER_NOTIFICATIONS_BASE, listNotifications, markNotificationRead, resolveNotificationHref } from "@/lib/notifications";

/**
 * Where a tapped phone notification lands (Android app push, backend services/push.py):
 * marks the notification read and forwards to its page, using the same rules as the
 * website's notification bell. Unknown or unlinked notifications go to the home page.
 */
export default function OpenNotificationPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const router = useRouter();

  useEffect(() => {
    let cancelled = false;
    (async () => {
      let href = "/account";
      try {
        const n = (await listNotifications(USER_NOTIFICATIONS_BASE)).find((x) => String(x.id) === id);
        if (n) {
          href = resolveNotificationHref(n, "user") ?? "/account";
          await markNotificationRead(USER_NOTIFICATIONS_BASE, n.id).catch(() => undefined);
        }
      } catch {
        /* fall back to home */
      }
      if (!cancelled) router.replace(href);
    })();
    return () => {
      cancelled = true;
    };
  }, [id, router]);

  return <AppLoading label="Opening…" />;
}
