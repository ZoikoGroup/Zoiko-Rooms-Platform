"use client";

import { useParams } from "next/navigation";
import { ListingFeeScreen } from "@/components/app/lister/ListingFeeScreen";

/** Listing fee / publish for one listing. */
export default function HostListingFeePage() {
  const { id } = useParams<{ id: string }>();
  return <ListingFeeScreen listingId={decodeURIComponent(id)} />;
}
