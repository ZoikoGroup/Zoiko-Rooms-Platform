"use client";

import { use, useEffect, useState, type FormEvent } from "react";
import { BadgeCheck, ShieldAlert, XCircle } from "lucide-react";
import { Logo } from "@/components/ui/Logo";
import { Button } from "@/components/ui/Button";
import { ThemeToggle } from "@/components/ui/ThemeToggle";
import { errorMessage } from "@/lib/user-api";
import { declineAgreement, signAgreement, viewAgreement, type AgreementView } from "@/lib/provider-agreement";

/** The provider reads the exact agreement text and signs it. Signing records the
 *  text's hash, a typed full legal name, an explicit acceptance, and the time, so
 *  there is a clear record of what was agreed. */
export default function ProviderAgreementPage({ searchParams }: { searchParams: Promise<{ token?: string }> }) {
  const { token } = use(searchParams);
  const [view, setView] = useState<AgreementView | null>(null);
  const [loadError, setLoadError] = useState("");
  const [name, setName] = useState("");
  const [accepted, setAccepted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [outcome, setOutcome] = useState<"signed" | "declined" | null>(null);

  useEffect(() => {
    if (!token) {
      setLoadError("This link is missing its token. Use the link from Zoiko Rooms' email.");
      return;
    }
    viewAgreement(token)
      .then(setView)
      .catch((err) => setLoadError(errorMessage(err, "This signing link is not valid.")));
  }, [token]);

  async function sign(e: FormEvent) {
    e.preventDefault();
    if (!token || !view) return;
    setBusy(true);
    setError("");
    try {
      await signAgreement(token, { typedName: name.trim(), accepted, documentHash: view.documentHash });
      setOutcome("signed");
    } catch (err) {
      setError(errorMessage(err, "Something went wrong. Please try again."));
    } finally {
      setBusy(false);
    }
  }

  async function decline() {
    if (!token) return;
    setBusy(true);
    setError("");
    try {
      await declineAgreement(token);
      setOutcome("declined");
    } catch (err) {
      setError(errorMessage(err, "Something went wrong. Please try again."));
    } finally {
      setBusy(false);
    }
  }

  const ready = name.trim().includes(" ") && name.trim().length >= 3 && accepted && !busy;

  return (
    <main className="min-h-screen bg-slate-50 px-4 py-10 dark:bg-slate-950">
      <div className="mx-auto max-w-2xl space-y-6">
        <div className="flex items-center justify-between">
          <Logo />
          <ThemeToggle />
        </div>

        <section className="space-y-4 rounded-2xl bg-white p-6 shadow-sm ring-1 ring-slate-200 dark:bg-slate-900 dark:ring-slate-800">
          <h1 className="font-heading text-xl font-bold text-primary-900 dark:text-white">Review and sign your agreement</h1>

          {loadError && (
            <p className="text-sm text-accent-700" role="alert">
              {loadError}
            </p>
          )}
          {!view && !loadError && (
            <p className="text-sm text-slate-400" role="status">
              Loading...
            </p>
          )}

          {outcome === "signed" && (
            <p
              className="flex items-start gap-2 rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-200"
              role="status"
            >
              <BadgeCheck className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              Thank you. Your agreement is signed. Zoiko Rooms will verify your authority for the room next. No renter
              details are shared until you are verified and the renter gives their permission.
            </p>
          )}
          {outcome === "declined" && (
            <p
              className="flex items-start gap-2 rounded-lg bg-slate-100 p-3 text-sm text-slate-700 dark:bg-slate-800 dark:text-slate-200"
              role="status"
            >
              <XCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              You declined. Nothing has been shared with the renter and Zoiko Rooms will not contact you about this again.
            </p>
          )}

          {view && !outcome && (
            <>
              <p className="text-sm text-slate-700 dark:text-slate-200">
                Please read the whole agreement before signing. It is the exact text that will be recorded.
              </p>
              <div
                tabIndex={0}
                aria-label="Agreement text"
                className="max-h-96 overflow-y-auto whitespace-pre-wrap rounded-xl bg-slate-50 p-4 text-xs leading-relaxed text-slate-800 dark:bg-slate-800/60 dark:text-slate-100"
              >
                {view.documentText}
              </div>

              <form onSubmit={sign} className="space-y-3">
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                  Your full legal name
                  <input
                    type="text"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    autoComplete="name"
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900"
                  />
                </label>
                <label className="flex items-start gap-2 text-xs text-slate-700 dark:text-slate-300">
                  <input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} className="mt-0.5" />
                  <span>
                    I have read this agreement, I am authorised to sign it for the provider named in it, and I accept it.
                  </span>
                </label>
                {error && (
                  <p className="text-sm text-accent-700" role="alert">
                    {error}
                  </p>
                )}
                <div className="flex flex-wrap items-center gap-3">
                  <Button type="submit" disabled={!ready}>
                    {busy ? "Signing..." : "Sign the agreement"}
                  </Button>
                  <button type="button" onClick={decline} disabled={busy} className="text-xs font-semibold text-slate-500 underline">
                    Decline
                  </button>
                </div>
                <p className="flex items-start gap-2 text-xs text-slate-500">
                  <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  Your name, the time, your device details and a fingerprint of this text are recorded as evidence of
                  your signature.
                </p>
              </form>
            </>
          )}
        </section>
      </div>
    </main>
  );
}
