"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { usePathname } from "next/navigation";
import { UserGuard } from "@/components/user/UserGuard";
import { UserSidebar } from "@/components/user/UserSidebar";
import { UserTopbar } from "@/components/user/UserTopbar";
import { UserChatPanel } from "@/components/user/chat/UserChatPanel";
import { UserChatLauncherFab } from "@/components/user/chat/UserChatLauncherFab";
import { AppFileLinks } from "@/components/app/AppFileLinks";
import { AppTabBar, useTabMode } from "@/components/app/AppTabBar";
import { AppShellProvider } from "@/components/app/AppShellContext";
import { AppNoSideScroll } from "@/components/app/AppNoSideScroll";
import { registerPushWithApp } from "@/lib/app/push";
import { useAppView } from "@/lib/app-view";

/**
 * Shell for the signed-in USER area. `/account/login` and `/account/register` sit
 * outside this route group so they render without the guard or the chrome.
 */
export default function AccountLayout({ children }: { children: React.ReactNode }) {
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);
  const [hasUnread, setHasUnread] = useState(false);
  const prevChatOpenRef = useRef(chatOpen);
  const pathname = usePathname();
  const { appView, inAndroidApp } = useAppView();
  // Keep the renter / landlord choice in step with the page in the Android app too (its
  // tab bar is native), so the Account menu's Renter / Landlord switch is always right.
  useTabMode();
  // Android app: register this phone for push notifications while signed in (UserGuard
  // only renders the shell's children once the session is confirmed).
  useEffect(() => (inAndroidApp ? registerPushWithApp() : undefined), [inAndroidApp]);
  const shellApi = useMemo(() => ({ openMenu: () => setMobileOpen(true), openChat: () => setChatOpen(true) }), []);

  useEffect(() => {
    if (prevChatOpenRef.current && !chatOpen) {
      const timer = setTimeout(() => setHasUnread(true), 2000);
      return () => clearTimeout(timer);
    }
    if (chatOpen) {
      setHasUnread(false);
    }
    prevChatOpenRef.current = chatOpen;
  }, [chatOpen]);

  const handleUnread = useCallback(() => setHasUnread(true), []);

  if (appView) {
    // The client's app design: each screen draws its own header; the drawer (sidebar)
    // still opens from Home's menu icon for every other page of the website.
    return (
      <UserGuard>
        <AppShellProvider value={shellApi}>
          <AppNoSideScroll />
          {inAndroidApp && <AppFileLinks />}
          <div className="min-h-screen bg-white dark:bg-slate-950">
            <UserSidebar
              collapsed={false}
              onToggleCollapse={() => undefined}
              mobileOpen={mobileOpen}
              onCloseMobile={() => setMobileOpen(false)}
              onOpenChat={() => setChatOpen(true)}
            />
            <main
              key={pathname}
              className={inAndroidApp ? "min-w-0" : "min-w-0 pb-[var(--zr-tabbar)]"}
              // Phone browser: the website's own bottom tab bar (the Android app's is native).
              style={inAndroidApp ? undefined : ({ "--zr-tabbar": "calc(3.5rem + env(safe-area-inset-bottom))" } as React.CSSProperties)}
            >
              {children}
            </main>
            {!inAndroidApp && <AppTabBar />}
          </div>
          <UserChatPanel open={chatOpen} onClose={() => setChatOpen(false)} onUnread={handleUnread} />
          {/* "Ask Zoiko" assistant: bottom right; moves up above a screen's sticky bottom
              buttons (and the phone browser's tab bar) so it never covers them (globals.css). */}
          {/* Hidden while the side menu is open, so it never floats over the menu's backdrop,
              and on Messages, which has its own Zoiko Rooms Support row (design screen 18). */}
          {!mobileOpen && !pathname.startsWith("/account/messages") && (
            <UserChatLauncherFab
              open={chatOpen}
              onToggle={() => setChatOpen((o) => !o)}
              hasUnread={hasUnread}
              className={inAndroidApp ? "zr-chat-fab right-4 h-12 w-12" : "zr-chat-fab zr-chat-fab-tabs right-4 h-12 w-12"}
            />
          )}
        </AppShellProvider>
      </UserGuard>
    );
  }

  return (
    <UserGuard>
      <AppShellProvider value={shellApi}>
      <div className="flex min-h-screen bg-slate-50 dark:bg-slate-950">
        <UserSidebar
          collapsed={collapsed}
          onToggleCollapse={() => setCollapsed((c) => !c)}
          mobileOpen={mobileOpen}
          onCloseMobile={() => setMobileOpen(false)}
          onOpenChat={() => setChatOpen(true)}
        />

        <div className="flex min-h-screen flex-1 flex-col min-w-0 w-full">
          <UserTopbar onOpenMobileSidebar={() => setMobileOpen(true)} />
          <main key={pathname} className="animate-fade-up flex-1 p-4 sm:p-6 lg:p-8 min-w-0">
            {children}
          </main>
        </div>
      </div>

      <UserChatPanel open={chatOpen} onClose={() => setChatOpen(false)} onUnread={handleUnread} />
      <UserChatLauncherFab open={chatOpen} onToggle={() => setChatOpen((o) => !o)} hasUnread={hasUnread} />
      </AppShellProvider>
    </UserGuard>
  );
}
