"use client";

import { use, useEffect, useState } from "react";
import Link from "next/link";
import { BadgeCheck, ShieldAlert } from "lucide-react";
import { Logo } from "@/components/ui/Logo";
import { Button } from "@/components/ui/Button";
import { ThemeToggle } from "@/components/ui/ThemeToggle";
import { errorMessage } from "@/lib/user-api";
import { getInvitation, optOutOfInvitations, respondToInvitation, type InvitationView } from "@/lib/external-rooms-admin";

/** The provider's side of Zoiko Rooms' "list your room" invitation email. No account is needed to read it or to
 *  opt out. The page shows only the area, room type and advertised rent from the email (never an address) and
 *  makes no claim that the room or the provider is verified. */
export default function ProviderInvitePage({ searchParams }: { searchParams: Promise<{ token?: string; action?: string }> }) {
  const { token, action } = use(searchParams);
  const [view, setView] = useState<InvitationView | null>(null);
  const [loadError, setLoadError] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!token) {
      setLoadError("This link is missing its token. Use the link from Zoiko Rooms' email.");
      return;
    }
    getInvitation(token).then(setView).catch((err) => setLoadError(errorMessage(err, "This link isn't valid.")));
  }, [token]);

  async function optOut() {
    if (!token) return;
    setBusy(true);
    setError("");
    try {
      setView(await optOutOfInvitations(token));
    } catch (err) {
      setError(errorMessage(err, "Something went wrong. Please try again."));
    } finally {
      setBusy(false);
    }
  }

  async function respond() {
    if (!token) return;
    setBusy(true);
    setError("");
    try {
      setView(await respondToInvitation(token));
    } catch (err) {
      setError(errorMessage(err, "Something went wrong. Please try again."));
    } finally {
      setBusy(false);
    }
  }

  const optedOut = view?.status === "OPTED_OUT";
  // After the provider says yes they sign in (or create an account) and land on the page that starts the draft listing.
  const claimPath = `/account/claim-invitation?token=${encodeURIComponent(token ?? "")}`;
  return (
    <main className="min-h-screen bg-slate-50 px-4 py-10 dark:bg-slate-950">
      <div className="mx-auto max-w-lg space-y-6">
        <div className="flex items-center justify-between">
          <Logo />
          <ThemeToggle />
        </div>

        <section className="space-y-4 rounded-2xl bg-white p-6 shadow-sm ring-1 ring-slate-200 dark:bg-slate-900 dark:ring-slate-800">
          <h1 className="font-heading text-xl font-bold text-primary-900 dark:text-white">
            You&apos;re invited to list your room on Zoiko Rooms
          </h1>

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

          {optedOut ? (
            <p
              className="flex items-center gap-2 rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-200"
              role="status"
            >
              <BadgeCheck className="h-4 w-4" aria-hidden="true" /> You won&apos;t be contacted by Zoiko Rooms again.
            </p>
          ) : (
            view && (
              <>
                <p className="text-sm text-slate-700 dark:text-slate-200">
                  We are Zoiko Rooms, a trading name of {view.senderEntity}. We came across a room that appears to be
                  advertised in <strong>{view.area || "your area"}</strong>
                  {view.roomType ? ` (${view.roomType.toLowerCase()}${view.rentText ? `, ${view.rentText}` : ""})` : ""} and
                  are inviting you to list it with us.
                </p>

                {action === "opt-out" ? (
                  <div className="space-y-3">
                    <p className="text-sm text-slate-600 dark:text-slate-300">
                      Stop all contact from Zoiko Rooms about rooms you advertise? We&apos;ll keep a one-way record of
                      your contact so we never message you again.
                    </p>
                    {error && (
                      <p className="text-sm text-accent-700" role="alert">
                        {error}
                      </p>
                    )}
                    <div className="flex flex-wrap items-center gap-3">
                      <Button disabled={busy} onClick={optOut}>
                        Opt out of contact
                      </Button>
                      <Link
                        className="text-xs underline"
                        href={`/provider/invite?token=${encodeURIComponent(token ?? "")}`}
                      >
                        Back
                      </Link>
                    </div>
                  </div>
                ) : (
                  <>
                    <div className="rounded-xl border border-slate-200 p-3 text-sm dark:border-slate-700">
                      <p className="font-semibold text-slate-800 dark:text-slate-100">List with Zoiko Rooms</p>
                      <p className="mt-1 text-xs text-slate-500">
                        Claim this room and list it yourself after Zoiko Rooms&apos; standard identity, property and
                        authority checks. You pay only the applicable Listing Fee. Zoiko Rooms charges no rental
                        commission and does not collect rent.
                      </p>
                      {error && (
                        <p className="mt-2 text-sm text-accent-700" role="alert">
                          {error}
                        </p>
                      )}
                      {view.responded ? (
                        <div className="mt-3 space-y-2">
                          <p className="flex items-center gap-2 text-sm text-emerald-700 dark:text-emerald-300" role="status">
                            <BadgeCheck className="h-4 w-4" aria-hidden="true" /> Thank you. We&apos;ve noted that you&apos;d
                            like to list this room.
                          </p>
                          <p className="text-xs text-slate-500">
                            Next, sign in or create a host account to start your listing. Nothing is published until you
                            complete the checks.
                          </p>
                          <div className="flex flex-wrap items-center gap-3">
                            <Link
                              href={`/account/login?next=${encodeURIComponent(claimPath)}`}
                              className="inline-flex rounded-xl bg-primary-700 px-4 py-2 text-sm font-semibold text-white hover:bg-primary-800"
                            >
                              Sign in to start my listing
                            </Link>
                            <Link
                              href={`/account/register?next=${encodeURIComponent(claimPath)}`}
                              className="text-sm font-semibold text-primary-800 underline dark:text-blue-300"
                            >
                              Create a host account
                            </Link>
                          </div>
                        </div>
                      ) : (
                        <Button className="mt-3" disabled={busy} onClick={respond}>
                          Yes, I&apos;d like to list this room
                        </Button>
                      )}
                    </div>
                    <p className="flex items-start gap-2 rounded-lg bg-amber-50 p-3 text-xs text-amber-800 dark:bg-amber-500/10 dark:text-amber-200">
                      <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                      Creating an account is not verification. Nothing is published until you complete the checks.
                    </p>
                    <p className="text-xs text-slate-500">
                      Not for you? You can ignore the email and nothing further happens.{" "}
                      <Link
                        className="underline"
                        href={`/provider/invite?token=${encodeURIComponent(token ?? "")}&action=opt-out`}
                      >
                        Ask us not to contact you again
                      </Link>
                      . <a className="underline" href={view.privacyUrl}>How we handle your information</a>.
                    </p>
                  </>
                )}
              </>
            )
          )}
        </section>
      </div>
    </main>
  );
}
