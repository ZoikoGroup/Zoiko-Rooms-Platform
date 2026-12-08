"use client";

import { useParams } from "next/navigation";
import { ListingOverview } from "@/components/app/lister/ListingOverview";

/** One listing: status, the 7 "List a room" steps and the next action. */
export default function HostListingPage() {
  const { id } = useParams<{ id: string }>();
  return <ListingOverview listingId={decodeURIComponent(id)} />;
}
