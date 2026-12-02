"use client";

import { use, useState } from "react";
import { BadgeCheck, ShieldAlert } from "lucide-react";
import { Logo } from "@/components/ui/Logo";
import { Button } from "@/components/ui/Button";
import { ThemeToggle } from "@/components/ui/ThemeToggle";
import { errorMessage } from "@/lib/user-api";
import { INTRODUCTION_FIELD_LABELS, redeemIntroduction } from "@/lib/provider-introduction";

/** ZR-SEARCH-003: a renter chose what to share with this provider. The link in
 *  Zoiko Rooms' email works once. It is opened by a button, not on page load, so
 *  an email scanner that merely visits the link cannot use it up. */
export default function ProviderIntroductionPage({
  searchParams,
}: {
  searchParams: Promise<{ token?: string; ref?: string }>;
}) {
  const { token, ref } = use(searchParams);
  const [fields, setFields] = useState<Record<string, string> | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function open() {
    if (!token || !ref) return;
    setBusy(true);
    setError("");
    try {
      setFields(await redeemIntroduction(token, ref));
    } catch (err) {
      setError(errorMessage(err, "This introduction link is not valid."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="min-h-screen bg-slate-50 px-4 py-10 dark:bg-slate-950">
      <div className="mx-auto max-w-lg space-y-6">
        <div className="flex items-center justify-between">
          <Logo />
          <ThemeToggle />
        </div>

        <section className="space-y-4 rounded-2xl bg-white p-6 shadow-sm ring-1 ring-slate-200 dark:bg-slate-900 dark:ring-slate-800">
          <h1 className="font-heading text-xl font-bold text-primary-900 dark:text-white">A renter would like to meet you</h1>

          {!token || !ref ? (
            <p className="text-sm text-accent-700" role="alert">
              This link is missing information. Use the link from Zoiko Rooms&apos; email.
            </p>
          ) : fields ? (
            <>
              <p className="flex items-center gap-2 rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-200" role="status">
                <BadgeCheck className="h-4 w-4" aria-hidden="true" /> The renter chose to share these details with you.
              </p>
              <dl className="grid gap-2 rounded-xl bg-slate-50 p-3 text-sm dark:bg-slate-800/60">
                {Object.entries(fields).map(([key, value]) => (
                  <div key={key}>
                    <dt className="text-xs text-slate-400">{INTRODUCTION_FIELD_LABELS[key] ?? key}</dt>
                    <dd className="text-slate-800 dark:text-slate-100">{value || "—"}</dd>
                  </div>
                ))}
              </dl>
              <p className="flex items-start gap-2 text-xs text-slate-500">
                <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                This link has now been used and will not show these details again. Save them now. Use them only to
                arrange this introduction. Zoiko Rooms does not handle rent or deposits; any tenancy payment is between
                you and the renter.
              </p>
            </>
          ) : (
            <>
              <p className="text-sm text-slate-700 dark:text-slate-200">
                You were invited to meet a renter through Zoiko Rooms, and they have chosen what to share with you. This
                link works <strong>once</strong>, so open it when you are ready to note the details down.
              </p>
              {error && <p className="text-sm text-accent-700" role="alert">{error}</p>}
              <Button onClick={open} disabled={busy}>
                {busy ? "Opening..." : "View the introduction"}
              </Button>
            </>
          )}
        </section>
      </div>
    </main>
  );
}
