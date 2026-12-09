"use client";

import { useMemo, useState } from "react";
import { Activity, ShieldAlert } from "lucide-react";
import { AppCard, AppEmpty, AppError, AppLoading, AppScreen, Divided, ListRow, PillTabs, SectionTitle } from "@/components/app/ui";
import { ActivityRow } from "@/components/app/lister/ListerBits";
import { useListerSnapshot } from "@/lib/app/lister-api";
import { buildActivity, needsVerificationAttention, type ActivityKind } from "@/lib/app/lister-logic";

type Filter = "all" | "applications" | "messages" | "sublets";

const FILTER_KINDS: Record<Filter, ActivityKind[] | null> = {
  all: null,
  applications: ["application", "decision"],
  messages: ["message"],
  sublets: ["sublet"],
};

/** Lister "Activity" tab: everything that happened on their listings, newest first. */
export function ListerActivity() {
  const { data, error, loading, reload } = useListerSnapshot();
  const [filter, setFilter] = useState<Filter>("all");
  const items = useMemo(() => (data ? buildActivity(data) : []), [data]);
  const shown = FILTER_KINDS[filter] ? items.filter((i) => FILTER_KINDS[filter]!.includes(i.kind)) : items;
  const attention = data ? data.listings.filter(needsVerificationAttention) : [];

  return (
    <AppScreen title="Activity" back subtitle="Applications, messages and requests on your listings.">
      <PillTabs
        tabs={[
          { key: "all", label: "All" },
          { key: "applications", label: "Applications" },
          { key: "messages", label: "Messages" },
          { key: "sublets", label: "Sublets" },
        ]}
        value={filter}
        onChange={setFilter}
      />
      {loading && !data ? (
        <AppLoading />
      ) : error && !data ? (
        <AppError message={error} onRetry={reload} />
      ) : (
        <>
          {filter === "all" && attention.length > 0 && (
            <>
              <SectionTitle>Listing verification</SectionTitle>
              <AppCard className="py-1">
                <Divided>
                  {attention.map((l) => (
                    <ListRow
                      key={l.id}
                      icon={<ShieldAlert />}
                      tone="accent"
                      title={l.name || "Untitled room"}
                      subtitle={l.rejectionReason || "Verification needs an update"}
                      href={`/account/host/listings/${encodeURIComponent(l.id)}`}
                    />
                  ))}
                </Divided>
              </AppCard>
            </>
          )}
          <div className="mt-4">
            {shown.length === 0 ? (
              <AppEmpty icon={<Activity />} title="Nothing here yet" text="New applications, messages and sublet requests will show up here." />
            ) : (
              <AppCard className="py-1">
                <Divided>
                  {shown.map((item) => (
                    <ActivityRow key={item.id} item={item} />
                  ))}
                </Divided>
              </AppCard>
            )}
          </div>
        </>
      )}
    </AppScreen>
  );
}
