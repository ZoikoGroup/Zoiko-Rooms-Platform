"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { Bell, Building2, FileText, Plus, Repeat, Settings, ShieldAlert } from "lucide-react";
import {
  AppButton,
  AppCard,
  AppEmpty,
  AppError,
  AppLoading,
  AppScreen,
  Chip,
  Divided,
  IconButton,
  ListRow,
  SectionTitle,
  SegmentTabs,
  StatTile,
} from "@/components/app/ui";
import { ActivityRow, ListingCard } from "@/components/app/lister/ListerBits";
import { useListerSnapshot } from "@/lib/app/lister-api";
import { buildActivity, dashboardCounts, needsVerificationAttention, sortListings, timeAgo } from "@/lib/app/lister-logic";

type Tab = "overview" | "listings" | "applications";

/** Screen 17: Lister Dashboard (Overview · Listings · Applications). */
export function ListerDashboard() {
  const { data, error, loading, reload } = useListerSnapshot();
  const [tab, setTab] = useState<Tab>("overview");

  const counts = useMemo(() => (data ? dashboardCounts(data) : null), [data]);
  const activity = useMemo(() => (data ? buildActivity({ ...data, limit: 6 }) : []), [data]);
  const attention = useMemo(() => (data ? data.listings.filter(needsVerificationAttention) : []), [data]);

  return (
    <AppScreen
      title="Dashboard"
      back
      action={
        <>
          <IconButton label="Activity" href="/account/host/activity">
            <Bell className="h-5 w-5" />
          </IconButton>
          <IconButton label="Settings" href="/account/host/settings">
            <Settings className="h-5 w-5" />
          </IconButton>
        </>
      }
    >
      <SegmentTabs
        tabs={[
          { key: "overview", label: "Overview" },
          { key: "listings", label: "Listings" },
          { key: "applications", label: "Applications" },
        ]}
        value={tab}
        onChange={setTab}
      />

      {loading && !data ? (
        <AppLoading />
      ) : error && !data ? (
        <AppError message={error} onRetry={reload} />
      ) : data && counts ? (
        <>
          {tab === "overview" && (
            <>
              <div className="mt-4 grid grid-cols-2 gap-3">
                <StatTile value={counts.activeListings} label="Active listings" href="/account/host/listings" />
                <StatTile value={counts.applications} label="Applications" href="/account/host/applications" />
                <StatTile value={counts.subletRequests} label={counts.subletRequests === 1 ? "Sublet request" : "Sublet requests"} href="/account/host/sublet-requests" />
                <StatTile value={counts.verificationAlerts} label="Verification alerts" href="/account/host/verification" />
              </div>

              {attention.length > 0 && (
                <>
                  <SectionTitle>Needs your attention</SectionTitle>
                  <AppCard className="py-1">
                    <Divided>
                      {attention.slice(0, 3).map((l) => (
                        <ListRow
                          key={l.id}
                          icon={<ShieldAlert />}
                          tone="accent"
                          title={l.name || "Untitled room"}
                          subtitle={l.rejectionReason || "Listing verification needs an update"}
                          href={`/account/host/listings/${encodeURIComponent(l.id)}`}
                        />
                      ))}
                    </Divided>
                  </AppCard>
                </>
              )}

              <SectionTitle
                action={
                  <Link href="/account/host/activity" className="text-xs font-semibold text-accent-600">
                    See all
                  </Link>
                }
              >
                Recent activity
              </SectionTitle>
              {activity.length === 0 ? (
                <AppCard>
                  <p className="text-sm text-slate-500">No activity yet. New applications, messages and sublet requests will show here.</p>
                </AppCard>
              ) : (
                <AppCard className="py-1">
                  <Divided>
                    {activity.map((item) => (
                      <ActivityRow key={item.id} item={item} />
                    ))}
                  </Divided>
                </AppCard>
              )}

              <div className="mt-5">
                <AppButton tone="accent" href="/account/host/list-a-room">
                  <Plus className="h-5 w-5" />
                  List a room
                </AppButton>
              </div>
            </>
          )}

          {tab === "listings" && (
            <div className="mt-4 space-y-3">
              {data.listings.length === 0 ? (
                <AppEmpty
                  icon={<Building2 />}
                  title="No listings yet"
                  text="List your first room. It takes a few minutes."
                  action={<AppButton tone="accent" href="/account/host/list-a-room">List a room</AppButton>}
                />
              ) : (
                <>
                  {sortListings(data.listings)
                    .filter((l) => l.state !== "ARCHIVED")
                    .map((l) => (
                      <ListingCard key={l.id} listing={l} />
                    ))}
                  <AppButton tone="outline" href="/account/host/listings">
                    All listings
                  </AppButton>
                </>
              )}
            </div>
          )}

          {tab === "applications" && (
            <div className="mt-4">
              {data.applications.length === 0 ? (
                <AppEmpty icon={<FileText />} title="No applications yet" text="Applications from renters for your rooms will appear here." />
              ) : (
                <AppCard className="py-1">
                  <Divided>
                    {[...data.applications]
                      .sort((a, b) => b.submittedAt.localeCompare(a.submittedAt))
                      .slice(0, 20)
                      .map((a) => (
                        <ListRow
                          key={a.id}
                          icon={<FileText />}
                          tone={a.status === "SUBMITTED" ? "accent" : "neutral"}
                          title={a.guestName || "Renter"}
                          subtitle={`${a.listingName} · ${timeAgo(a.submittedAt)}`}
                          right={
                            a.status === "SUBMITTED" ? (
                              <Chip tone="warning" icon={false}>
                                New
                              </Chip>
                            ) : a.status === "WITHDRAWN" ? (
                              <Chip tone="neutral" icon={false}>
                                Withdrawn
                              </Chip>
                            ) : (
                              <Chip tone="success">Decided</Chip>
                            )
                          }
                          href={`/account/host/applications?applicationId=${a.id}`}
                        />
                      ))}
                  </Divided>
                </AppCard>
              )}
              {counts.subletRequests > 0 && (
                <AppCard href="/account/host/sublet-requests" className="mt-3 flex items-center gap-3">
                  <Repeat className="h-5 w-5 text-primary-700" />
                  <span className="flex-1 text-sm font-semibold text-slate-800 dark:text-white">
                    {counts.subletRequests} sublet request{counts.subletRequests === 1 ? "" : "s"} waiting
                  </span>
                </AppCard>
              )}
            </div>
          )}
        </>
      ) : null}
    </AppScreen>
  );
}
