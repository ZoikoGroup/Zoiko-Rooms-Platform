"use client";

import { Suspense } from "react";
import { AppViewSwitch } from "@/components/app/AppViewSwitch";
import { AppLoading } from "@/components/app/ui";
import { ManageListingsScreen } from "@/components/app/lister/ManageListingsScreen";
import { HostingListingsManager } from "@/components/user/HostingListingsManager";

/** The website's full listing manager (the app's Listings tab links here for full editing). */
export default function HostManageListingsPage() {
  return (
    <Suspense fallback={<AppLoading />}>
      <AppViewSwitch app={<ManageListingsScreen />} desktop={<HostingListingsManager />} />
    </Suspense>
  );
}
