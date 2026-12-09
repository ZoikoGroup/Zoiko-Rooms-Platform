"use client";

import { useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Building2, Plus, SlidersHorizontal } from "lucide-react";
import { AppButton, AppEmpty, AppError, AppLoading, AppScreen, IconButton, PillTabs } from "@/components/app/ui";
import { ListingCard } from "@/components/app/lister/ListerBits";
import { ListingFeeScreen } from "@/components/app/lister/ListingFeeScreen";
import { useListerSnapshot } from "@/lib/app/lister-api";
import { needsVerificationAttention, sortListings } from "@/lib/app/lister-logic";
import type { HostedListing } from "@/lib/types";

type Filter = "all" | "live" | "action" | "drafts";

function matches(l: HostedListing, f: Filter) {
  if (f === "live") return l.state === "PUBLISHED";
  if (f === "drafts") return l.state === "DRAFT" || l.state === "REVIEW";
  if (f === "action") return l.state === "APPROVED" || needsVerificationAttention(l) || l.state === "PAUSED";
  return l.state !== "ARCHIVED";
}

/**
 * Lister "Listings" tab. Stripe's listing-fee checkout returns here
 * (?stripeCheckout=…&checkoutSessionId=…, set by the backend), so that return is
 * finished on the Listing fee screen.
 */
export function ListerListings() {
  const params = useSearchParams();
  const checkoutSessionId = params.get("checkoutSessionId");
  if (checkoutSessionId) {
    return <ListingFeeScreen checkoutSessionId={checkoutSessionId} stripeReturn={params.get("stripeCheckout") === "cancel" ? "cancel" : "success"} />;
  }
  return <ListingsList />;
}

function ListingsList() {
  const { data, error, loading, reload } = useListerSnapshot();
  const [filter, setFilter] = useState<Filter>("all");
  const shown = useMemo(() => (data ? sortListings(data.listings.filter((l) => matches(l, filter))) : []), [data, filter]);

  return (
    <AppScreen
      title="Listings"
      back
      subtitle="Your rooms and where each one is up to."
      action={
        <IconButton label="Manage listings" href="/account/host/listings/manage">
          <SlidersHorizontal className="h-5 w-5" />
        </IconButton>
      }
      footer={
        <AppButton tone="accent" href="/account/host/list-a-room">
          <Plus className="h-5 w-5" />
          List a room
        </AppButton>
      }
    >
      <PillTabs
        tabs={[
          { key: "all", label: "All" },
          { key: "live", label: "Live" },
          { key: "action", label: "Needs action" },
          { key: "drafts", label: "Drafts" },
        ]}
        value={filter}
        onChange={setFilter}
      />
      {loading && !data ? (
        <AppLoading />
      ) : error && !data ? (
        <AppError message={error} onRetry={reload} />
      ) : shown.length === 0 ? (
        <AppEmpty
          icon={<Building2 />}
          title={filter === "all" ? "No listings yet" : "Nothing here"}
          text={filter === "all" ? "List your first room and renters can find it." : "No listings match this filter."}
        />
      ) : (
        <div className="mt-3 space-y-3">
          {shown.map((l) => (
            <ListingCard key={l.id} listing={l} />
          ))}
        </div>
      )}
    </AppScreen>
  );
}
