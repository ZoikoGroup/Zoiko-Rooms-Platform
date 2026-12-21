import { ExternalSearchMarketsManager } from "@/components/admin/ExternalSearchMarketsManager";
import { requireSuperAdmin } from "@/lib/api";

export default async function AdminExternalSearchPage() {
  await requireSuperAdmin();

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-heading text-2xl font-extrabold text-primary-900 dark:text-white">External search</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Turn on the two main switches, pick a region, and turn it on. Visitors then see rooms from other sources (such as RentCast) for that region. Contacting owners is not changed here.
        </p>
      </div>
      <ExternalSearchMarketsManager />
    </div>
  );
}
