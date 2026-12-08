"use client";

import { AppScreen } from "@/components/app/ui";
import { HostingListingsManager } from "@/components/user/HostingListingsManager";

/**
 * The website's full listing manager inside an app screen: editing every field
 * (room, pricing, house rules, legal details), photos, verification and archiving.
 * The app's own Listings tab links here for anything beyond its quick actions.
 */
export function ManageListingsScreen() {
  return (
    <AppScreen title="Manage listings" back="/account/host/listings">
      <HostingListingsManager />
    </AppScreen>
  );
}
