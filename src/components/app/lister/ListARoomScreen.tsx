"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { ShieldCheck } from "lucide-react";
import { AppButton, AppCard, AppScreen, Notice, StepList } from "@/components/app/ui";
import { ListARoomWizard, submitOutcomeMessage, type SubmitOutcome } from "@/components/user/ListARoomWizard";
import { Toast, useToast } from "@/components/user/ui";
import { useUserSession } from "@/components/user/UserSessionContext";
import { listingSteps } from "@/lib/app/lister-logic";
import { listHostedListings } from "@/lib/user-api";

/**
 * Screen 15: List a room. The design's 7-step overview; "Continue" runs the
 * website's own List-a-Room wizard (same fields, same checks, same saves), then
 * opens the new listing, where the remaining steps (house rules, legal details,
 * documents, the listing fee) carry on.
 */
export function ListARoomScreen() {
  const router = useRouter();
  const { user, identityVerified, loading } = useUserSession();
  const { toast, showToast } = useToast();
  const [open, setOpen] = useState(false);
  const knownIds = useRef<Set<string> | null>(null);

  // Remember which listings exist now, to find the one the wizard creates.
  useEffect(() => {
    listHostedListings()
      .then((all) => {
        knownIds.current = new Set(all.map((l) => l.id));
      })
      .catch(() => {
        knownIds.current = null;
      });
  }, []);

  async function onCreated(outcome: SubmitOutcome) {
    setOpen(false);
    const { text, tone } = submitOutcomeMessage(outcome);
    showToast(text, tone);
    try {
      const all = await listHostedListings();
      const created = all.find((l) => !knownIds.current?.has(l.id));
      if (created) {
        router.push(
          created.state === "APPROVED"
            ? `/account/host/listings/${encodeURIComponent(created.id)}/fee`
            : `/account/host/listings/${encodeURIComponent(created.id)}`,
        );
        return;
      }
    } catch {
      /* fall through to the list */
    }
    router.push("/account/host/listings");
  }

  const steps = listingSteps(null);

  return (
    <AppScreen
      title="List a room"
      subtitle="Seven steps. Add the property, room and price now, then finish the rest from your listing. You can save a draft and come back."
      back="/account/host/listings"
      footer={
        <AppButton tone="accent" onClick={() => setOpen(true)} disabled={loading}>
          Continue
        </AppButton>
      }
    >
      {!loading && !identityVerified && (
        <div className="mb-3">
          <Notice tone="warning" icon={<ShieldCheck />} title="Verify your identity to publish">
            You can create a draft now. A listing goes live only after your identity, the property and your authority to let it are verified.{" "}
            <Link href="/account/identity" className="font-semibold underline">
              Verify identity
            </Link>
          </Notice>
        </div>
      )}
      <AppCard className="py-0">
        <StepList steps={steps.map((s, i) => ({ title: s.title, subtitle: s.subtitle, state: s.state, onClick: i === 0 ? () => setOpen(true) : undefined }))} />
      </AppCard>
      <ListARoomWizard
        open={open}
        onClose={() => setOpen(false)}
        onCreated={onCreated}
        contact={{ name: user?.fullName ?? "", phone: user?.phone ?? "", email: user?.email ?? "" }}
      />
      <Toast toast={toast} />
    </AppScreen>
  );
}
