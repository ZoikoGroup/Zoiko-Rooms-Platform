"use client";

import { Suspense } from "react";
import { AppViewSwitch } from "@/components/app/AppViewSwitch";
import { AppLoading } from "@/components/app/ui";
import { ListerListings } from "@/components/app/lister/ListerListings";
import { HostingListingsManager } from "@/components/user/HostingListingsManager";

export default function HostListingsPage() {
  // Both read ?checkoutSessionId= (Stripe's return from the listing fee checkout).
  return (
    <Suspense fallback={<AppLoading />}>
      <AppViewSwitch app={<ListerListings />} desktop={<HostingListingsManager />} />
    </Suspense>
  );
}
