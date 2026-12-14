import { PageTitle } from "@/components/app/ui";
import { RenterDisputesManager } from "@/components/user/RenterDisputesManager";

export default function RenterDisputesPage() {
  return (
    <div className="space-y-6">
      <div>
        <PageTitle title="Disputes" className="font-heading text-2xl font-extrabold text-primary-900 dark:text-white" />
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Claims raised against or by you on a rental. You can respond, share evidence, negotiate a settlement or
          escalate for review.
        </p>
      </div>
      <RenterDisputesManager />
    </div>
  );
}
