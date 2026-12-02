import { ExternalInterestsManager } from "@/components/admin/ExternalInterestsManager";
import { requireSuperAdmin } from "@/lib/api";

export default async function AdminExternalRoomsPage() {
  await requireSuperAdmin();

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-heading text-2xl font-extrabold text-primary-900 dark:text-white">Interested rooms</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Only the rooms a customer clicked Interested on, from sources other than Zoiko Rooms. Opening a request is free
          and shows the customer and the room. Click Look up owner to fetch the owner (one RentCast request), then invite
          them by email (when the source gave a contact) or by a posted letter. Details here are for admins only and are
          never shown to renters.
        </p>
      </div>
      <ExternalInterestsManager />
    </div>
  );
}
