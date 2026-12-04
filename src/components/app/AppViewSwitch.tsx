"use client";

import { useAppView } from "@/lib/app-view";

/**
 * Renders the app-design screen in app view (Android app / phone) and the existing
 * website component everywhere else. Use it in a route's page.tsx so the desktop
 * website stays exactly as it was:
 *
 *   <AppViewSwitch app={<RenterHome />} desktop={<UserDashboardHome />} />
 */
export function AppViewSwitch({ app, desktop }: { app: React.ReactNode; desktop: React.ReactNode }) {
  const { appView, hydrated } = useAppView();
  if (appView) return <>{app}</>;
  // Before hydration the server's desktop markup is hidden on phones (globals.css), so
  // the desktop layout never flashes before the app screen replaces it.
  // The wrapper stays after hydration (display: contents) so the desktop tree isn't remounted.
  return <div className={hydrated ? "contents" : "contents zr-desktop-pending"}>{desktop}</div>;
}

/** For app-only routes (e.g. /account/saved): on desktop, show `desktop` or a pointer. */
export function AppOnly({ children, desktop }: { children: React.ReactNode; desktop?: React.ReactNode }) {
  const { appView } = useAppView();
  return <>{appView ? children : (desktop ?? children)}</>;
}
