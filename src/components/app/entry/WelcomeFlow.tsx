"use client";

import { useEffect, useState } from "react";
import Image from "next/image";
import { useRouter } from "next/navigation";
import { ArrowRight, Building2, FileText, Headphones, Home, MessageCircle, ShieldCheck } from "lucide-react";
import { AppButton, AppHero, IconTile } from "@/components/app/ui";
import { getCurrentUser } from "@/lib/user-auth";
import { markWelcomeSeen, writeChosenRole, type AppTabMode } from "@/lib/app-view";
import { cn } from "@/lib/utils";

const ROOM_PHOTO = "/1.png";
const APP_ICON = "/zoikorooms-icon-png.png";
const WORDMARK = "/logo.webp";

export const TRUST_POINTS = [
  { icon: ShieldCheck, title: "Verified profiles", text: "Every listing and user is verified" },
  { icon: FileText, title: "Clear rental records", text: "Keep a complete record from start to finish" },
  { icon: MessageCircle, title: "Secure communication", text: "Message in-app and protect your privacy" },
  { icon: Headphones, title: "Support when needed", text: "Real people, ready to help" },
] as const;

/** Where a role choice sends a new person: register, then their workspace. */
export function registerHrefForRole(role: AppTabMode): string {
  return role === "lister" ? `/account/register?next=${encodeURIComponent("/account/host")}` : "/account/register";
}

type Step = "welcome" | "onboarding" | "role";

/**
 * Client design screens 1-3: Splash / Welcome, Onboarding, Role selection.
 * Shown once, on first run in the app (UserGuard sends signed-out visitors here).
 */
export function WelcomeFlow() {
  const router = useRouter();
  const [step, setStep] = useState<Step>("welcome");
  const [checking, setChecking] = useState(true);

  // Already signed in: nothing to introduce.
  useEffect(() => {
    let cancelled = false;
    getCurrentUser()
      .then((me) => {
        if (cancelled) return;
        if (me) router.replace("/account");
        else setChecking(false);
      })
      .catch(() => !cancelled && setChecking(false));
    return () => {
      cancelled = true;
    };
  }, [router]);

  function signIn() {
    markWelcomeSeen();
    router.push("/account/login");
  }

  function pickRole(role: AppTabMode) {
    writeChosenRole(role);
    markWelcomeSeen();
    router.push(registerHrefForRole(role));
  }

  if (checking) return <div className="min-h-dvh w-full bg-white dark:bg-slate-950" aria-busy="true" />;

  return (
    <div className="mx-auto flex min-h-dvh w-full max-w-lg flex-col bg-white dark:bg-slate-950">
      {step === "welcome" && <WelcomeScreen onStart={() => setStep("onboarding")} onSignIn={signIn} />}
      {step === "onboarding" && <OnboardingScreen onNext={() => setStep("role")} onSignIn={signIn} />}
      {step === "role" && <RoleScreen onPick={pickRole} onBack={() => setStep("onboarding")} onSignIn={signIn} />}
    </div>
  );
}

function WelcomeScreen({ onStart, onSignIn }: { onStart: () => void; onSignIn: () => void }) {
  return (
    <div className="flex min-h-dvh flex-col">
      <div className="flex flex-col items-center px-6 pt-16 pb-8 text-center">
        <Image src={APP_ICON} alt="" width={88} height={88} priority className="h-[88px] w-[88px] rounded-[22px] shadow-lg shadow-accent-900/20" />
        <Image src={WORDMARK} alt="Zoiko Rooms" width={220} height={48} priority className="mt-6 h-11 w-auto object-contain dark:brightness-0 dark:invert" />
        <p className="mt-3 text-[17px] leading-snug text-primary-700 dark:text-slate-200">
          Verified rooms.
          <br />
          Clearer rental journeys.
        </p>
      </div>
      <div className="relative flex-1 overflow-hidden">
        <Image src={ROOM_PHOTO} alt="" fill priority sizes="(max-width: 512px) 100vw, 512px" className="object-cover object-[50%_35%]" />
        <div className="absolute inset-0 bg-gradient-to-b from-white via-white/0 to-primary-950/70 dark:from-slate-950" />
        <div className="absolute inset-x-0 bottom-0 space-y-3 px-6 pb-[calc(2rem+env(safe-area-inset-bottom))]">
          <AppButton onClick={onStart}>Get started</AppButton>
          <AppButton tone="outline" onClick={onSignIn} className="border-white bg-white">
            Sign in
          </AppButton>
        </div>
      </div>
    </div>
  );
}

function OnboardingScreen({ onNext, onSignIn }: { onNext: () => void; onSignIn: () => void }) {
  return (
    <div className="flex min-h-dvh flex-col px-6 pt-12 pb-[calc(1.5rem+env(safe-area-inset-bottom))]">
      <div className="flex justify-end">
        <button type="button" onClick={onSignIn} className="text-sm font-semibold text-primary-700 dark:text-white">
          Sign in
        </button>
      </div>
      <AppHero className="mt-4" title="Find a verified room you can trust." subtitle="Search private rooms for 30 nights or longer." />
      <div className="relative mt-5 h-44 overflow-hidden rounded-2xl">
        <Image src={ROOM_PHOTO} alt="" fill sizes="(max-width: 512px) 100vw, 512px" className="object-cover object-[50%_40%]" />
      </div>
      <ul className="mt-5 space-y-3">
        {TRUST_POINTS.map(({ icon: Icon, title }) => (
          <li key={title} className="flex items-center gap-3 text-sm font-medium text-slate-700 dark:text-slate-200">
            <span className="flex h-7 w-7 items-center justify-center rounded-full text-primary-700 dark:text-primary-200">
              <Icon className="h-5 w-5" />
            </span>
            {title}
          </li>
        ))}
      </ul>
      <div className="mt-auto flex items-center justify-between pt-6">
        <Dots active={1} />
        <button
          type="button"
          onClick={onNext}
          aria-label="Next"
          className="flex h-14 w-14 items-center justify-center rounded-full bg-accent-600 text-white shadow-lg shadow-accent-900/25 hover:bg-accent-700"
        >
          <ArrowRight className="h-6 w-6" />
        </button>
      </div>
    </div>
  );
}

function RoleScreen({ onPick, onBack, onSignIn }: { onPick: (role: AppTabMode) => void; onBack: () => void; onSignIn: () => void }) {
  return (
    <div className="flex min-h-dvh flex-col px-6 pt-12 pb-[calc(1.5rem+env(safe-area-inset-bottom))]">
      <div className="flex justify-between">
        <button type="button" onClick={onBack} className="text-sm font-semibold text-slate-500">
          Back
        </button>
        <button type="button" onClick={onSignIn} className="text-sm font-semibold text-primary-700 dark:text-white">
          Sign in
        </button>
      </div>
      <AppHero className="mt-6" title="How will you use Zoiko Rooms?" />
      <div className="mt-8 space-y-4">
        <RoleCard
          icon={<Home />}
          tone="primary"
          title="I'm a Renter / Tenant"
          text="Find and apply for verified private rooms."
          onClick={() => onPick("renter")}
        />
        <RoleCard
          icon={<Building2 />}
          tone="accent"
          title="I'm a Landlord / Agent"
          text="List a room and manage applications."
          onClick={() => onPick("lister")}
        />
      </div>
      <p className="mt-8 text-center text-sm text-primary-600 dark:text-primary-200">You can switch roles anytime in your account.</p>
      <div className="mt-auto flex justify-center pt-6">
        <Dots active={2} />
      </div>
    </div>
  );
}

function RoleCard({ icon, title, text, tone, onClick }: { icon: React.ReactNode; title: string; text: string; tone: "primary" | "accent"; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex w-full items-center gap-4 rounded-2xl border border-slate-200 bg-white p-4 text-left shadow-[0_1px_2px_rgba(15,23,42,0.04)] transition-colors hover:bg-slate-50 active:bg-slate-100 dark:border-white/10 dark:bg-slate-900 dark:hover:bg-white/5"
    >
      <IconTile tone={tone} size="lg">
        {icon}
      </IconTile>
      <span className="min-w-0 flex-1">
        <span className="block text-[15px] font-bold text-primary-700 dark:text-white">{title}</span>
        <span className="mt-0.5 block text-sm text-slate-500 dark:text-slate-400">{text}</span>
      </span>
      <ArrowRight className="h-5 w-5 shrink-0 text-slate-400" />
    </button>
  );
}

function Dots({ active }: { active: number }) {
  return (
    <div className="flex gap-1.5" aria-hidden>
      {[0, 1, 2].map((i) => (
        <span key={i} className={cn("h-2 rounded-full transition-all", i === active ? "w-5 bg-accent-600" : "w-2 bg-slate-300 dark:bg-white/20")} />
      ))}
    </div>
  );
}
