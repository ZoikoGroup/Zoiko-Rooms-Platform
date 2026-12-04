"use client";

import { useCallback, useEffect, useState } from "react";
import type { Application, HostedListing, RentalConversation, SubletRequest } from "@/lib/types";
import { errorMessage, listHostConversations, listHostedApplications, listHostedListings, listHostedSubletRequests } from "@/lib/user-api";

/** Everything the lister dashboard, listings and activity screens read. */
export interface ListerSnapshot {
  listings: HostedListing[];
  applications: Application[];
  sublets: SubletRequest[];
  conversations: RentalConversation[];
}

/**
 * Loads the lister's listings (required) and their applications, sublet requests and
 * conversations (each optional: a failure there leaves that part empty rather than
 * failing the whole screen, as the website's managers do).
 */
export async function loadListerSnapshot(): Promise<ListerSnapshot> {
  const [listings, applications, sublets, conversations] = await Promise.all([
    listHostedListings(),
    listHostedApplications().catch(() => [] as Application[]),
    listHostedSubletRequests().catch(() => [] as SubletRequest[]),
    listHostConversations().catch(() => [] as RentalConversation[]),
  ]);
  return { listings, applications, sublets, conversations };
}

export function useListerSnapshot() {
  const [data, setData] = useState<ListerSnapshot | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const reload = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setData(await loadListerSnapshot());
    } catch (err) {
      setError(errorMessage(err, "Couldn't load your listings."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  return { data, error, loading, reload };
}
