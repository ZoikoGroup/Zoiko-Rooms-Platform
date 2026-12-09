"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { listHostRentalRecords, listHostedApplications } from "@/lib/user-api";
import {
  ChevronLeft,
  ChevronRight,
  ClipboardList,
  CreditCardIcon,
  DoorOpen,
  HelpCircle,
  Home,
  LayoutDashboard,
  LogOut,
  MailOpen,
  Menu,
  MessageCircle,
  NotepadText,
  Receipt,
  Repeat,
  Scale,
  Search,
  Settings,
  ShieldCheck,
  ShieldCheckIcon,
  X,
} from "lucide-react";
import { Logo } from "@/components/ui/Logo";
import { cn } from "@/lib/utils";
import { userLogout } from "@/lib/user-auth";

const navGroups = [
  {
    label: "",
    items: [{ href: "/account", label: "Dashboard", icon: LayoutDashboard }],
  },
  {
    label: "RENT",
    items: [
      { href: "/account/rent", label: "Find a Room", icon: Search },
      { href: "/account/applications", label: "My Applications", icon: ClipboardList },
      // { href: "/account/room-requests", label: "Room Requests", icon: MessagesSquare },
      { href: "/account/rentals", label: "My Rentals", icon: DoorOpen },
      { href: "/account/rent-payments", label: "Rent & Deposit Payments", icon: Receipt },
      { href: "/account/sublets", label: "Sublet Requests", icon: Repeat },
      { href: "/account/disputes", label: "Disputes", icon: Scale },
    ],
  },
  {
    label: "HOST",
    items: [
      { href: "/account/host", label: "Properties & Rooms", icon: Home },
      { href: "/account/host/listings", label: "Listings", icon: Menu },
      { href: "/account/host/applications", label: "Applications", icon: MailOpen },
      {href:"/account/host/rental-records",label: "Rental Records",icon:NotepadText},
      { href: "/account/host/payments", label: "Payments", icon: CreditCardIcon },
      { href: "/account/host/verification", label: "Verification", icon: ShieldCheckIcon },
      { href: "/account/host/disputes", label: "Disputes", icon: Scale },
       { href: "/account/host/sublet-requests", label: "Sublet Requests", icon: Repeat },
    ],
  },
  {
    label: "ACCOUNT",
    items: [
      { href: "/account/settings", label: "Settings", icon: Settings },
      { href: "/account/support", label: "Help & Support", icon: HelpCircle },
      { href: "/account/identity", label: "Identity Verification", icon: ShieldCheck },
      // { href: "/account/payments", label: "Payment History", icon: CreditCard },
      //{ href: "/account/profile", label: "Profile", icon: UserCircle2 },
    ],
  },
];

export function UserSidebar({
  collapsed,
  onToggleCollapse,
  mobileOpen,
  onCloseMobile,
  onOpenChat,
}: {
  collapsed: boolean;
  onToggleCollapse: () => void;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  /** Opens the existing USER chat panel (rendered by the account shell layout) --
   *  this sidebar never renders chat UI itself, just triggers it. */
  onOpenChat: () => void;
}) {
  const pathname = usePathname();
  const [badgeCounts, setBadgeCounts] = useState<{ applications?: number; rentalRecords?: number }>({});

  useEffect(() => {
    let active = true;
    async function loadCounts() {
      // Both endpoints return [] for a user with no hosted properties.
      const [apps, records] = await Promise.allSettled([listHostedApplications(), listHostRentalRecords()]);
      if (!active) return;
      const pending = apps.status === "fulfilled" ? apps.value.filter((a) => a.status === "SUBMITTED").length : 0;
      const waitingOnHost =
        records.status === "fulfilled"
          ? records.value.filter((r) => r.nextAction !== "NONE" && r.nextAction !== "AWAITING_RENTER_SIGNATURE").length
          : 0;
      setBadgeCounts({
        applications: pending > 0 ? pending : undefined,
        rentalRecords: waitingOnHost > 0 ? waitingOnHost : undefined,
      });
    }
    loadCounts();
    return () => {
      active = false;
    };
  }, [pathname]);

  async function handleLogout() {
    await userLogout();
    // A full page load: no client-side (_rsc) fetch of the login page, and no signed-in page state left behind (BUG-040).
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- deliberate full load
    window.location.href = "/account/login";
  }

  return (
    <>
      {mobileOpen && (
        <button
          aria-label="Close sidebar"
          onClick={onCloseMobile}
          className="fixed inset-0 z-40 bg-primary-900/50 backdrop-blur-sm lg:hidden"
        />
      )}

      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-50 flex flex-col bg-primary-900 text-primary-100 transition-all duration-300 ease-in-out lg:sticky lg:top-0 lg:h-screen lg:translate-x-0",
          collapsed ? "w-72 lg:w-[76px]" : "w-72",
          mobileOpen ? "translate-x-0" : "-translate-x-full"
        )}
      >
        <div className="bg-noise pointer-events-none absolute inset-0 opacity-20" />

        <div className="relative flex items-center justify-between px-5 py-5">
          <div className={cn(collapsed && "lg:hidden")}>
            <Logo variant="light" href="/account" imgClassName="h-6 w-auto object-contain" />
          </div>
          {collapsed && (
            <span className="mx-auto hidden h-9 w-9 items-center justify-center rounded-xl bg-primary-700 font-heading text-sm font-extrabold text-white lg:flex">
              Z
            </span>
          )}
          <button onClick={onCloseMobile} className="text-primary-200 hover:text-white lg:hidden">
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="relative hidden px-3 lg:block">
          <button
            onClick={onToggleCollapse}
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            className={cn(
              "flex w-full items-center gap-2.5 rounded-xl px-3.5 py-2.5 text-xs font-semibold text-primary-300 transition-colors hover:bg-white/10 hover:text-white",
              collapsed && "justify-center"
            )}
          >
            {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
            <span className={cn(collapsed && "hidden")}>Collapse</span>
          </button>
        </div>

        <nav className="relative mt-2 flex-1 space-y-4 overflow-y-auto px-3 pb-4 max-lg:[scrollbar-width:none] max-lg:[&::-webkit-scrollbar]:hidden">
          {navGroups.map((group) => (
            <div key={group.label || "root"} className="space-y-1">
              {group.label && (
                <p
                  className={cn(
                    "px-3.5 pt-2 text-[10px] font-bold uppercase tracking-widest text-primary-400",
                    collapsed && "lg:hidden"
                  )}
                >
                  {group.label}
                </p>
              )}
              {group.items.map((item) => {
                const Icon = item.icon;
                const active = pathname === item.href;
                const badge =
                  item.href === "/account/host/applications"
                    ? badgeCounts.applications
                    : item.href === "/account/host/rental-records"
                    ? badgeCounts.rentalRecords
                    : undefined;

                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={onCloseMobile}
                    title={collapsed ? item.label : undefined}
                    className={cn(
                      "group relative flex items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm font-medium transition-all duration-200",
                      active
                        ? "bg-white text-primary-800 shadow-lg shadow-primary-900/30"
                        : "text-primary-200 hover:bg-white/10 hover:text-white",
                      collapsed && "lg:justify-center"
                    )}
                  >
                    <Icon
                      className={cn(
                        "h-[18px] w-[18px] shrink-0 transition-transform duration-200",
                        !active && "group-hover:scale-110"
                      )}
                    />
                    <span className={cn(collapsed && "lg:hidden")}>{item.label}</span>
                    {badge !== undefined && badge > 0 && !collapsed && (
                      <span className="ml-auto inline-flex items-center justify-center rounded-full bg-rose-600 px-2 py-0.5 text-xs font-bold text-white shadow-xs">
                        {badge}
                      </span>
                    )}
                    {active && (
                      <span className="absolute -left-3 top-1/2 h-5 w-1 -translate-y-1/2 rounded-r-full bg-accent-600" />
                    )}
                  </Link>
                );
              })}
            </div>
          ))}
        </nav>

        <div className="relative space-y-1 border-t border-white/10 p-3 max-lg:pb-[calc(1.25rem+env(safe-area-inset-bottom))]">
          <button
            onClick={() => {
              onOpenChat();
              onCloseMobile();
            }}
            title={collapsed ? "Ask Zoiko" : undefined}
            aria-label="Open Ask Zoiko AI assistant"
            className={cn(
              "flex w-full items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm font-medium text-primary-200 transition-colors hover:bg-white/10 hover:text-white",
              collapsed && "lg:justify-center"
            )}
          >
            <MessageCircle className="h-[18px] w-[18px] shrink-0" />
            <span className={cn(collapsed && "lg:hidden")}>Ask Zoiko</span>
          </button>
          <button
            onClick={handleLogout}
            title={collapsed ? "Logout" : undefined}
            className={cn(
              "flex w-full items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm font-medium text-primary-200 transition-colors hover:bg-accent-600/90 hover:text-white",
              // Phones: the last item, set apart as a clear sign-out button.
              "max-lg:mt-2 max-lg:justify-center max-lg:border max-lg:border-accent-500/50 max-lg:bg-accent-600/15 max-lg:py-3 max-lg:font-semibold max-lg:text-red-200 max-lg:active:bg-accent-600",
              collapsed && "lg:justify-center"
            )}
          >
            <LogOut className="h-[18px] w-[18px] shrink-0" />
            <span className={cn(collapsed && "lg:hidden")}>Logout</span>
          </button>
        </div>
      </aside>
    </>
  );
}
