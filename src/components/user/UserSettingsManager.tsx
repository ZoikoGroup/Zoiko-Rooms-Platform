"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import {
  AlertTriangle,
  Bell,
  Camera,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Download,
  Eye,
  EyeOff,
  Lock,
  LogOut,
  Mail,
  Settings,
  Shield,
  SlidersHorizontal,
  Trash2,
  User,
} from "lucide-react";
import { useUserSession } from "@/components/user/UserSessionContext";
import { Toast, useToast } from "@/components/user/ui";
import { Modal } from "@/components/ui/Modal";
import { Loader } from "@/components/ui/Loader";
import { PhoneInputWithCountry } from "@/components/ui/PhoneInputWithCountry";
import { changeUserPassword, requestPasswordReset, updateUserProfile } from "@/lib/user-auth";
import { PasswordChecklist } from "@/components/ui/PasswordChecklist";
import { passwordProblems, weakPasswordMessage } from "@/lib/password-policy";
import {
  USER_NOTIFICATIONS_BASE,
  getNotificationPreferences,
  updateNotificationPreferences,
} from "@/lib/notifications";
import {
  closeAccount,
  deleteAccount,
  dataExportUrl,
  errorMessage,
  getAccountClosureCheck,
  getPendingEmailChange,
  getUserPreferences,
  profilePhotoUrl,
  removeProfilePhoto,
  requestEmailChange,
  resendEmailConfirmation,
  signOutOtherSessions,
  updateUserPreferences,
  uploadProfilePhoto,
} from "@/lib/user-api";
import type { AccountClosureCheck, NotificationCategory, NotificationPreference, UserPreferences } from "@/lib/types";
import { cn } from "@/lib/utils";
import { applyUserPreferences } from "@/lib/display-preferences";

export type SettingsSection = "profile" | "security" | "notifications" | "preferences" | "privacy" | "account";
export type UserRoleMode = "host" | "renter";

const SECTIONS: Array<{ id: SettingsSection; label: string; hint: string; icon: typeof User }> = [
  { id: "profile", label: "Profile", hint: "Name, phone, photo and email", icon: User },
  { id: "security", label: "Sign-in & security", hint: "Password and signed-in devices", icon: Shield },
  { id: "notifications", label: "Notifications", hint: "Choose what we tell you about", icon: Bell },
  { id: "preferences", label: "Preferences", hint: "Theme, language and display", icon: SlidersHorizontal },
  { id: "privacy", label: "Privacy & data", hint: "Download or manage your data", icon: Lock },
  { id: "account", label: "Account", hint: "Sign out or close your account", icon: Settings },
];

const isSection = (v: string): v is SettingsSection => SECTIONS.some((s) => s.id === v);

// Categories a user can switch off; the rest are always delivered.
const OPTABLE: Array<{ key: NotificationCategory; title: string; description: string }> = [
  { key: "LEASING", title: "Listings, applications & agreements", description: "Listings submitted for review, applications, offers and agreements." },
  { key: "OCCUPANCY", title: "Tenancies & sublets", description: "Move-ins, move-outs, notices, change requests and sublet requests." },
  { key: "PAYMENTS", title: "Payments", description: "Payments, payouts, refunds, deposits and listing fees." },
];
// Always delivered -- safety notices and replies to your own support requests
// can't be silenced (backend NOTIFICATION_OPTABLE_CATEGORIES). Shown as a
// "Required" label, not a disabled switch, so it doesn't look broken (ZR-61).
const ALWAYS_ON: Array<{ title: string; description: string; why: string }> = [
  {
    title: "Disputes & safety",
    description: "Disputes, safety reports and identity checks.",
    why: "Required so you never miss a deadline or a safety notice.",
  },
  {
    title: "Account & support",
    description: "Replies to your support requests and account security.",
    why: "Required -- these answer requests you made and protect your account.",
  },
];

const LANGUAGES: Array<[UserPreferences["language"], string]> = [
  ["en-GB", "English (UK)"],
  ["en-US", "English (US)"],
];
const REGIONS: Array<[UserPreferences["region"], string]> = [
  ["GB", "United Kingdom"],
  ["US", "United States"],
  ["IN", "India"],
];
const TIME_ZONES = ["Europe/London", "Asia/Kolkata", "America/New_York", "America/Chicago", "America/Los_Angeles"];

const cardCls = "space-y-4 rounded-2xl border border-neutral-200 bg-white p-5 shadow-xs dark:border-neutral-800 dark:bg-neutral-900";
const inputCls =
  "mt-1 w-full rounded-xl border border-neutral-300 bg-white p-2.5 text-sm outline-none focus:border-primary-700 dark:border-neutral-700 dark:bg-neutral-900 dark:text-white";
const selectCls =
  "mt-1 w-full rounded-full border border-neutral-300 bg-white px-4 py-2.5 text-sm outline-none cursor-pointer focus:border-primary-700 dark:border-neutral-700 dark:bg-neutral-900 dark:text-white";
const primaryBtn = "rounded-xl bg-primary-900 px-4 py-2 text-xs font-bold text-white hover:bg-primary-800 disabled:opacity-50";
const secondaryBtn =
  "rounded-xl border border-neutral-300 bg-white px-4 py-2 text-xs font-bold text-neutral-800 hover:bg-neutral-50 disabled:opacity-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200";

function Toggle({ checked, onChange, disabled, label }: { checked: boolean; onChange: (v: boolean) => void; disabled?: boolean; label: string }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        "relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition disabled:opacity-60",
        checked ? "bg-primary-800" : "bg-neutral-300 dark:bg-neutral-700",
      )}
    >
      <span className={cn("inline-block h-5 w-5 rounded-full bg-white shadow transition", checked ? "translate-x-5" : "translate-x-0.5")} />
    </button>
  );
}

export function UserSettingsManager({
  defaultSection = "profile",
  startWithList = true,
}: {
  defaultSection?: SettingsSection;
  /**
   * Phones show the sections as a list first and open one when it is tapped. False opens
   * `defaultSection` straight away (the Profile page). Wide screens always show both.
   */
  startWithList?: boolean;
  /** Kept for the host settings route; the sections are the same for both. */
  initialRole?: UserRoleMode;
}) {
  const router = useRouter();
  const { user, identityVerified, refreshUser } = useUserSession();
  const { toast, showToast } = useToast();
  const [section, setSection] = useState<SettingsSection>(defaultSection);
  // Phones: true while one section is open, false while the list of sections shows.
  const [sectionOpen, setSectionOpen] = useState(!startWithList);

  // A section opened from the list is a history entry (#notifications), so the phone's
  // Back button returns to the list. A link with a #section opens that section.
  useEffect(() => {
    if (!startWithList) return;
    function sync() {
      const hash = window.location.hash.slice(1);
      if (isSection(hash)) {
        setSection(hash);
        setSectionOpen(true);
      } else {
        setSectionOpen(false);
      }
    }
    sync();
    window.addEventListener("popstate", sync);
    window.addEventListener("hashchange", sync);
    return () => {
      window.removeEventListener("popstate", sync);
      window.removeEventListener("hashchange", sync);
    };
  }, [startWithList]);

  function openSection(id: SettingsSection) {
    setSection(id);
    setSectionOpen(true);
    if (startWithList && window.location.hash !== `#${id}`) {
      window.history.pushState(window.history.state, "", `#${id}`);
    }
    window.scrollTo({ top: 0 });
  }

  // The header's Back arrow: on a phone with a section open from the list, back to the
  // list; otherwise leave Settings for the page before (the Account menu when opened directly).
  function leaveSettings() {
    const phone = !window.matchMedia("(min-width: 1024px)").matches;
    if (startWithList && sectionOpen && phone) return backToList();
    const before = startWithList && window.location.hash ? 2 : 1;
    if (window.history.length > before) window.history.go(-before);
    else router.push("/account/menu");
  }

  function backToList() {
    if (window.location.hash) window.history.back();
    else setSectionOpen(false);
  }

  // Profile
  const [displayName, setDisplayName] = useState(user?.fullName ?? "");
  const [phone, setPhone] = useState(user?.phone ?? "");
  const [phoneError, setPhoneError] = useState<string | undefined>();
  const [savingProfile, setSavingProfile] = useState(false);
  const [photoBusy, setPhotoBusy] = useState(false);
  const [pendingEmail, setPendingEmail] = useState<string | null>(null);
  const [resendingConfirmation, setResendingConfirmation] = useState(false);

  // Server-backed settings
  const [prefs, setPrefs] = useState<UserPreferences | null>(null);
  const [notif, setNotif] = useState<NotificationPreference | null>(null);
  const [closure, setClosure] = useState<AccountClosureCheck | null>(null);
  const [loadError, setLoadError] = useState("");
  const [savingPrefs, setSavingPrefs] = useState(false);

  // Modals
  const [modal, setModal] = useState<null | "email" | "password" | "close" | "delete">(null);
  const [busy, setBusy] = useState(false);
  const [modalError, setModalError] = useState("");
  const [newEmail, setNewEmail] = useState("");
  const [emailPassword, setEmailPassword] = useState("");
  const [oldPassword, setOldPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showOldPassword, setShowOldPassword] = useState(false);
  const [showNewPassword, setShowNewPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [showEmailPassword, setShowEmailPassword] = useState(false);
  const [showClosePassword, setShowClosePassword] = useState(false);
  const [closePassword, setClosePassword] = useState("");
  const [closeReason, setCloseReason] = useState("");
  const [deleteConfirm, setDeleteConfirm] = useState("");

  useEffect(() => {
    if (user) {
      setDisplayName(user.fullName);
      setPhone(user.phone);
    }
  }, [user]);

  const load = useCallback(async () => {
    setLoadError("");
    try {
      const [p, n, c, e] = await Promise.all([
        getUserPreferences(),
        getNotificationPreferences(USER_NOTIFICATIONS_BASE),
        getAccountClosureCheck(),
        getPendingEmailChange(),
      ]);
      setPrefs(p);
      setNotif(n);
      setClosure(c);
      setPendingEmail(e.pendingEmail);
    } catch (err) {
      setLoadError(errorMessage(err, "Could not load your settings"));
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const profileDirty = useMemo(
    () => !!user && (displayName.trim() !== user.fullName || phone.trim() !== user.phone),
    [user, displayName, phone],
  );

  function openModal(m: typeof modal) {
    setModalError("");
    setNewEmail("");
    setEmailPassword("");
    setOldPassword("");
    setNewPassword("");
    setConfirmPassword("");
    setClosePassword("");
    setCloseReason("");
    setDeleteConfirm("");
    setModal(m);
  }

  async function saveProfile() {
    if (!displayName.trim()) return showToast("Display name can't be empty.", "error");
    if (phoneError) return showToast(phoneError, "error");
    setSavingProfile(true);
    try {
      await updateUserProfile(displayName.trim(), phone.trim());
      await refreshUser();
      showToast("Profile saved.");
    } catch (err) {
      showToast(errorMessage(err, "Could not save your profile"), "error");
    } finally {
      setSavingProfile(false);
    }
  }

  async function handlePhoto(file: File | undefined) {
    if (!file) return;
    if (file.size > 5 * 1024 * 1024) return showToast("Photo must be 5 MB or smaller.", "error");
    setPhotoBusy(true);
    try {
      await uploadProfilePhoto(file);
      await refreshUser();
      showToast("Profile photo updated.");
    } catch (err) {
      showToast(errorMessage(err, "Could not upload the photo"), "error");
    } finally {
      setPhotoBusy(false);
    }
  }

  async function handleRemovePhoto() {
    setPhotoBusy(true);
    try {
      await removeProfilePhoto();
      await refreshUser();
      showToast("Profile photo removed.");
    } catch (err) {
      showToast(errorMessage(err, "Could not remove the photo"), "error");
    } finally {
      setPhotoBusy(false);
    }
  }

  async function savePrefs(changes: Partial<UserPreferences>, message = "Saved.") {
    setSavingPrefs(true);
    try {
      const saved = await updateUserPreferences(changes);
      setPrefs(saved);
      // Density and motion change at once; dates use the new format on the next page.
      applyUserPreferences(saved);
      showToast(message);
    } catch (err) {
      showToast(errorMessage(err, "Could not save"), "error");
    } finally {
      setSavingPrefs(false);
    }
  }

  async function saveNotif(next: NotificationPreference) {
    const previous = notif;
    setNotif(next);
    try {
      setNotif(await updateNotificationPreferences(USER_NOTIFICATIONS_BASE, next));
    } catch (err) {
      setNotif(previous);
      showToast(errorMessage(err, "Could not save notification settings"), "error");
    }
  }

  async function submitEmailChange(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalError("");
    try {
      const res = await requestEmailChange(newEmail.trim(), emailPassword);
      setPendingEmail(res.pendingEmail);
      setModal(null);
      showToast(`We sent a confirmation link to ${res.pendingEmail}.`);
    } catch (err) {
      setModalError(errorMessage(err, "Could not start the email change"));
    } finally {
      setBusy(false);
    }
  }

  async function submitPassword(e: FormEvent) {
    e.preventDefault();
    const personal = { email: user?.email, name: user?.fullName };
    if (passwordProblems(newPassword, personal).length > 0) return setModalError(weakPasswordMessage(newPassword, personal));
    if (newPassword === oldPassword) return setModalError("New password must be different from your current password.");
    if (newPassword !== confirmPassword) return setModalError("The new passwords don't match.");
    setBusy(true);
    setModalError("");
    try {
      await changeUserPassword(oldPassword, newPassword);
      setModal(null);
      showToast("Password changed. Other sessions have been signed out.");
    } catch (err) {
      setModalError(errorMessage(err, "Could not change your password"));
    } finally {
      setBusy(false);
    }
  }

  // An account made through Google sign-in has no password yet. The reset link goes to the account's own email, so
  // opening it proves the person owns the address; the page it opens lets them choose a password.
  async function sendSetPasswordLink() {
    if (!user) return;
    setBusy(true);
    try {
      await requestPasswordReset(user.email);
      showToast(`We've emailed a link to ${user.email} so you can set a password.`);
    } catch (err) {
      showToast(errorMessage(err, "Could not send the link. Please try again."), "error");
    } finally {
      setBusy(false);
    }
  }

  async function handleSignOutOthers() {
    setBusy(true);
    try {
      await signOutOtherSessions();
      showToast("Signed out of all other sessions.");
    } catch (err) {
      showToast(errorMessage(err, "Could not sign out other sessions"), "error");
    } finally {
      setBusy(false);
    }
  }

  async function submitClose(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalError("");
    try {
      await closeAccount(closePassword, closeReason.trim());
      router.replace("/account/login");
    } catch (err) {
      setModalError(errorMessage(err, "Could not close your account"));
      setBusy(false);
    }
  }

  async function submitDelete(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalError("");
    try {
      await deleteAccount(closePassword, closeReason.trim());
      router.replace("/account/login");
    } catch (err) {
      setModalError(errorMessage(err, "Could not delete your account"));
      setBusy(false);
    }
  }

  if (!user) return <Loader label="Loading settings..." />;

  return (
    <div className="space-y-6 pb-16">
      <Toast toast={toast} />

      {/* "< Settings" on one line, like every other app screen (AppHeader). */}
      <header>
        <div className="flex min-h-11 items-center gap-3">
          <button
            type="button"
            onClick={leaveSettings}
            aria-label="Back"
            className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-white text-slate-900 shadow-[0_2px_10px_rgba(15,23,42,0.14)] ring-1 ring-black/[0.03] transition active:scale-95 active:bg-slate-50 dark:bg-slate-800 dark:text-white dark:ring-white/10"
          >
            <ChevronLeft className="h-6 w-6" strokeWidth={2.25} />
          </button>
          {/* Phones: an open section is its own page, titled with its name (Back returns to
              the list). Wide screens keep "Settings" with the sidebar beside the section. */}
          <h1 className="min-w-0 flex-1 truncate font-heading text-2xl font-bold leading-tight text-primary-700 sm:text-3xl dark:text-white">
            <span className="lg:hidden">{sectionOpen ? SECTIONS.find((x) => x.id === section)?.label : "Settings"}</span>
            <span className="hidden lg:inline">Settings</span>
          </h1>
        </div>
        <p className={cn("mt-2 text-sm text-neutral-600 dark:text-neutral-300", sectionOpen && "hidden lg:block")}>
          Your profile, sign-in, notifications and account.
        </p>
      </header>

      {loadError && (
        <div className="rounded-2xl border border-rose-200 bg-rose-50 p-3 text-sm font-semibold text-rose-800 dark:border-rose-900 dark:bg-rose-950/30 dark:text-rose-300">
          {loadError}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-[220px_minmax(0,1fr)]">
        {/* Phones: a vertical list (tap one to open it). Wide screens: a sidebar beside the section. */}
        <nav
          className={cn(
            "flex-col overflow-hidden rounded-2xl border border-neutral-200 bg-white divide-y divide-neutral-100 dark:border-neutral-800 dark:bg-neutral-900 dark:divide-neutral-800",
            "lg:flex lg:gap-1 lg:divide-y-0 lg:rounded-none lg:border-0 lg:bg-transparent lg:dark:bg-transparent",
            sectionOpen ? "hidden" : "flex",
          )}
          aria-label="Settings sections"
        >
          {SECTIONS.map(({ id, label, hint, icon: Icon }) => (
            <button
              key={id}
              type="button"
              onClick={() => openSection(id)}
              aria-current={section === id && sectionOpen ? "page" : undefined}
              className={cn(
                "flex w-full items-center gap-3 px-4 py-3.5 text-left text-sm font-semibold transition",
                "lg:gap-2 lg:rounded-xl lg:px-3 lg:py-2",
                section === id
                  ? "lg:bg-primary-50 lg:text-primary-900 lg:dark:bg-primary-950/40 lg:dark:text-white"
                  : "lg:text-neutral-600 lg:hover:bg-neutral-100 lg:dark:text-neutral-400 lg:dark:hover:bg-neutral-800",
                "text-neutral-900 active:bg-neutral-50 dark:text-white dark:active:bg-neutral-800",
              )}
            >
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-primary-50 text-primary-800 dark:bg-primary-950/40 dark:text-primary-200 lg:h-auto lg:w-auto lg:bg-transparent lg:text-current lg:dark:bg-transparent">
                <Icon className="h-4 w-4" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block">{label}</span>
                <span className="block truncate text-xs font-medium text-neutral-500 dark:text-neutral-400 lg:hidden">{hint}</span>
              </span>
              <ChevronRight className="h-4 w-4 shrink-0 text-neutral-400 lg:hidden" aria-hidden />
            </button>
          ))}
        </nav>

        <div className={cn("space-y-5 lg:block", sectionOpen ? "block" : "hidden")}>
          {section === "profile" && (
            <>
              <section className={cardCls}>
                <div className="flex items-center gap-4">
                  <div className="relative h-16 w-16 shrink-0 overflow-hidden rounded-full bg-neutral-200 dark:bg-neutral-700">
                    {user.hasAvatar ? (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img src={profilePhotoUrl(user.avatarUpdatedAt)} alt="" className="h-full w-full object-cover" />
                    ) : (
                      <span className="flex h-full w-full items-center justify-center text-xl font-bold text-neutral-600 dark:text-neutral-200">
                        {(user.fullName || user.email).charAt(0).toUpperCase()}
                      </span>
                    )}
                  </div>
                  <div className="min-w-0">
                    <p className="truncate font-bold text-neutral-900 dark:text-white">{user.fullName}</p>
                    <p className="flex items-center gap-1 text-xs text-neutral-500">
                      {identityVerified ? (
                        <>
                          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" /> Identity verified
                        </>
                      ) : (
                        "Identity not verified yet"
                      )}
                    </p>
                    <div className="mt-2 flex gap-2">
                      <label className={cn(secondaryBtn, "inline-flex cursor-pointer items-center gap-1.5", photoBusy && "pointer-events-none opacity-50")}>
                        <Camera className="h-3.5 w-3.5" /> {user.hasAvatar ? "Change photo" : "Add photo"}
                        <input
                          type="file"
                          accept="image/jpeg,image/png,image/webp"
                          className="sr-only"
                          onChange={(e) => {
                            handlePhoto(e.target.files?.[0]);
                            e.target.value = "";
                          }}
                        />
                      </label>
                      {user.hasAvatar && (
                        <button type="button" disabled={photoBusy} onClick={handleRemovePhoto} className={secondaryBtn}>
                          Remove
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              </section>

              <section className={cardCls}>
                <label className="block text-xs font-bold text-neutral-700 dark:text-neutral-300">
                  Display name
                  <input value={displayName} onChange={(e) => setDisplayName(e.target.value)} maxLength={255} className={inputCls} />
                </label>
                <PhoneInputWithCountry value={phone} onChange={setPhone} error={phoneError} onErrorChange={setPhoneError} />
                <div className="flex justify-end">
                  <button type="button" disabled={!profileDirty || savingProfile} onClick={saveProfile} className={primaryBtn}>
                    {savingProfile ? "Saving…" : "Save profile"}
                  </button>
                </div>
              </section>

              <section className={cardCls}>
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <p className="text-xs font-bold text-neutral-700 dark:text-neutral-300">Sign-in email</p>
                    <p className="text-sm text-neutral-900 dark:text-white">{user.email}</p>
                    {pendingEmail && (
                      <p className="mt-1 text-xs text-amber-700">
                        Waiting for you to confirm {pendingEmail} — check that inbox for the link.
                      </p>
                    )}
                    {!pendingEmail && !user.emailVerified && (
                      <p className="mt-1 text-xs text-amber-700">
                        Not confirmed yet — check your inbox for the link we sent.{" "}
                        <button
                          type="button"
                          disabled={resendingConfirmation}
                          onClick={async () => {
                            setResendingConfirmation(true);
                            try {
                              await resendEmailConfirmation();
                              showToast(`We sent a new confirmation link to ${user.email}.`);
                            } catch (err) {
                              showToast(errorMessage(err, "Could not send the confirmation email"), "error");
                            } finally {
                              setResendingConfirmation(false);
                            }
                          }}
                          className="font-bold underline disabled:opacity-60"
                        >
                          {resendingConfirmation ? "Sending…" : "Resend email"}
                        </button>
                      </p>
                    )}
                  </div>
                  <button type="button" onClick={() => openModal("email")} className={cn(secondaryBtn, "inline-flex items-center gap-1.5")}>
                    <Mail className="h-3.5 w-3.5" /> Change
                  </button>
                </div>
              </section>
            </>
          )}

          {section === "security" && (
            <>
              <section className={cardCls}>
                {user?.hasPassword === false ? (
                  <div className="flex flex-col items-start gap-3 sm:flex-row sm:items-center sm:justify-between" aria-label="No password set">
                    <div>
                      <p className="font-bold text-neutral-900 dark:text-white">Password</p>
                      <p className="text-xs text-neutral-500">
                        You signed in with Google, so this account has no password yet. Set one if you want to sign in with
                        your email, or to confirm sensitive actions such as approving a sublet or changing your email.
                      </p>
                    </div>
                    <button type="button" onClick={sendSetPasswordLink} disabled={busy} className={secondaryBtn}>
                      Email me a link to set a password
                    </button>
                  </div>
                ) : (
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <p className="font-bold text-neutral-900 dark:text-white">Password</p>
                      <p className="text-xs text-neutral-500">Changing it signs you out everywhere else.</p>
                    </div>
                    <button type="button" onClick={() => openModal("password")} className={cn(secondaryBtn, "shrink-0 whitespace-nowrap")}>
                      Change password
                    </button>
                  </div>
                )}
              </section>
              <section className={cardCls}>
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <p className="font-bold text-neutral-900 dark:text-white">Other sessions</p>
                    <p className="text-xs text-neutral-500">
                      Lost a device or signed in somewhere public? Sign out of every session except this one.
                    </p>
                  </div>
                  <button type="button" disabled={busy} onClick={handleSignOutOthers} className={cn(secondaryBtn, "inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap")}>
                    <LogOut className="h-3.5 w-3.5" /> Sign out others
                  </button>
                </div>
              </section>
            </>
          )}

          {section === "notifications" && (
            <section className={cardCls}>
              {!notif || !prefs ? (
                <Loader label="Loading…" />
              ) : (
                <>
                  <h2 className="font-heading text-base font-bold text-neutral-900 dark:text-white">Notifications</h2>
                  <p className="text-xs text-neutral-500">These choices apply to notifications in the app and to emails.</p>
                  <ul className="divide-y divide-neutral-100 dark:divide-neutral-800">
                    {OPTABLE.map((c) => {
                      const on = !notif.optedOutCategories.includes(c.key);
                      return (
                        <li key={c.key} className="flex items-center justify-between gap-4 py-3">
                          <div>
                            <p className="text-sm font-semibold text-neutral-900 dark:text-white">{c.title}</p>
                            <p className="text-xs text-neutral-500">{c.description}</p>
                          </div>
                          <Toggle
                            label={c.title}
                            checked={on}
                            onChange={(v) =>
                              saveNotif({
                                ...notif,
                                optedOutCategories: v
                                  ? notif.optedOutCategories.filter((k) => k !== c.key)
                                  : [...notif.optedOutCategories, c.key],
                              })
                            }
                          />
                        </li>
                      );
                    })}
                    {ALWAYS_ON.map((c) => (
                      <li key={c.title} className="flex items-center justify-between gap-4 py-3">
                        <div>
                          <p className="text-sm font-semibold text-neutral-900 dark:text-white">{c.title}</p>
                          <p className="text-xs text-neutral-500">{c.description}</p>
                          <p className="text-xs text-neutral-400">{c.why}</p>
                        </div>
                        <span className="shrink-0 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-bold text-emerald-700 ring-1 ring-emerald-200 dark:bg-emerald-500/10 dark:text-emerald-300 dark:ring-emerald-500/30">
                          Required
                        </span>
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </section>
          )}

          {section === "preferences" && (
            <section className={cardCls}>
              {!prefs ? (
                <Loader label="Loading…" />
              ) : (
                <div className="grid gap-4 sm:grid-cols-2">
                  {(
                    [
                      ["Language", "language", LANGUAGES],
                      ["Region & formats", "region", REGIONS],
                    ] as const
                  ).map(([label, key, options]) => (
                    <label key={key} className="text-xs font-bold text-neutral-700 dark:text-neutral-300">
                      {label}
                      <select
                        value={prefs[key]}
                        disabled={savingPrefs}
                        onChange={(e) => savePrefs({ [key]: e.target.value } as Partial<UserPreferences>)}
                        className={selectCls}
                      >
                        {options.map(([value, text]) => (
                          <option key={value} value={value}>{text}</option>
                        ))}
                      </select>
                    </label>
                  ))}
                  <label className="text-xs font-bold text-neutral-700 dark:text-neutral-300">
                    Time zone
                    <select value={prefs.timeZone} disabled={savingPrefs} onChange={(e) => savePrefs({ timeZone: e.target.value })} className={selectCls}>
                      {Array.from(new Set([prefs.timeZone, ...TIME_ZONES])).map((tz) => (
                        <option key={tz} value={tz}>{tz}</option>
                      ))}
                    </select>
                  </label>
                  <label className="text-xs font-bold text-neutral-700 dark:text-neutral-300">
                    Time format
                    <select
                      value={prefs.timeFormat}
                      disabled={savingPrefs}
                      onChange={(e) => savePrefs({ timeFormat: e.target.value as UserPreferences["timeFormat"] })}
                      className={selectCls}
                    >
                      <option value="24h">24-hour</option>
                      <option value="12h">12-hour</option>
                    </select>
                  </label>
                  <label className="text-xs font-bold text-neutral-700 dark:text-neutral-300">
                    Density
                    <select
                      value={prefs.density}
                      disabled={savingPrefs}
                      onChange={(e) => savePrefs({ density: e.target.value as UserPreferences["density"] })}
                      className={selectCls}
                    >
                      <option value="comfortable">Comfortable</option>
                      <option value="compact">Compact</option>
                    </select>
                  </label>
                  <label className="text-xs font-bold text-neutral-700 dark:text-neutral-300">
                    Motion
                    <select
                      value={prefs.motion}
                      disabled={savingPrefs}
                      onChange={(e) => savePrefs({ motion: e.target.value as UserPreferences["motion"] })}
                      className={selectCls}
                    >
                      <option value="system">Follow my device</option>
                      <option value="reduce">Reduce motion</option>
                    </select>
                  </label>
                </div>
              )}
            </section>
          )}

          {section === "privacy" && (
            <>
              <section className={cardCls}>
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <p className="font-bold text-neutral-900 dark:text-white">Download your data</p>
                    <p className="text-xs text-neutral-500">
                      Your profile, applications, tenancies, rent records, listings, support cases and notifications as a JSON file.
                    </p>
                  </div>
                  <a href={dataExportUrl()} className={cn(secondaryBtn, "inline-flex items-center gap-1.5")}>
                    <Download className="h-3.5 w-3.5" /> Download
                  </a>
                </div>
              </section>
              {prefs && (
                <section className={cardCls}>
                  {(
                    [
                      ["personalizedRecommendations", "Personalised recommendations", "In Find a Room, show rooms in cities you've applied to or searched first when sorting by Best match."],
                    ] as const
                  ).map(([key, title, description]) => (
                    <div key={key} className="flex items-center justify-between gap-4">
                      <div>
                        <p className="text-sm font-semibold text-neutral-900 dark:text-white">{title}</p>
                        <p className="text-xs text-neutral-500">{description}</p>
                      </div>
                      <Toggle label={title} checked={prefs[key]} disabled={savingPrefs} onChange={(v) => savePrefs({ [key]: v } as Partial<UserPreferences>)} />
                    </div>
                  ))}
                  <p className="text-xs text-neutral-500">
                    Agreements, rent records and dispute files are kept for their legal retention periods even if you close your account.
                  </p>
                </section>
              )}
            </>
          )}

          {section === "account" && (
            <>
              {prefs && (
                <section className={cardCls}>
                  <label className="block text-xs font-bold text-neutral-700 dark:text-neutral-300">
                    Open this workspace after sign-in
                    <select
                      value={prefs.defaultWorkspace}
                      disabled={savingPrefs}
                      onChange={(e) => savePrefs({ defaultWorkspace: e.target.value as UserPreferences["defaultWorkspace"] })}
                      className={selectCls}
                    >
                      <option value="renter">Renter</option>
                      <option value="host">Host</option>
                    </select>
                  </label>
                </section>
              )}
              <section className={cn(cardCls, "border-rose-200 dark:border-rose-900")}>
                <div className="flex items-center gap-2 text-rose-800 dark:text-rose-300">
                  <AlertTriangle className="h-4 w-4" />
                  <h2 className="font-heading text-base font-bold">Close account</h2>
                </div>
                {!closure ? (
                  <Loader label="Checking…" />
                ) : closure.canClose ? (
                  <p className="text-xs text-neutral-600 dark:text-neutral-300">
                    Nothing is blocking closure. You&apos;ll be signed out and won&apos;t be able to sign in again.
                  </p>
                ) : (
                  <>
                    <p className="text-xs text-neutral-600 dark:text-neutral-300">Resolve these first:</p>
                    <ul className="space-y-1 text-xs">
                      {closure.blockers.map((b) => (
                        <li key={b.code} className="flex justify-between rounded-lg border border-neutral-200 p-2 dark:border-neutral-800">
                          <span>{b.label}</span>
                          <strong>{b.count}</strong>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
                <div className="flex justify-end">
                  <button
                    type="button"
                    disabled={!closure?.canClose}
                    onClick={() => openModal("close")}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-rose-700 px-4 py-2 text-xs font-bold text-white disabled:opacity-50"
                  >
                    <Trash2 className="h-3.5 w-3.5" /> Close account
                  </button>
                </div>
              </section>
              <section className={cn(cardCls, "border-rose-200 dark:border-rose-900")}>
                <div className="flex items-center gap-2 text-rose-800 dark:text-rose-300">
                  <AlertTriangle className="h-4 w-4" />
                  <h2 className="font-heading text-base font-bold">Delete account and data</h2>
                </div>
                <p className="text-xs text-neutral-600 dark:text-neutral-300">
                  Permanently erases your name, contact details, identity documents, photo, saved rooms, alerts and
                  notifications. Agreements, rent and dispute records are kept for as long as the law requires, without
                  your name, email or phone. This can&apos;t be undone.
                </p>
                {closure && !closure.canClose && (
                  <p className="text-xs text-neutral-600 dark:text-neutral-300">Resolve the items listed above first.</p>
                )}
                <div className="flex justify-end">
                  <button
                    type="button"
                    disabled={!closure?.canClose}
                    onClick={() => openModal("delete")}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-rose-700 px-4 py-2 text-xs font-bold text-white disabled:opacity-50"
                  >
                    <Trash2 className="h-3.5 w-3.5" /> Delete account
                  </button>
                </div>
              </section>
            </>
          )}
        </div>
      </div>

      {modal === "email" && (
        <Modal open onClose={() => setModal(null)} title="Change sign-in email">
          <form onSubmit={submitEmailChange} className="space-y-4 text-xs">
            <p className="text-neutral-600 dark:text-neutral-300">
              We&apos;ll email a confirmation link to the new address. Your email stays {user.email} until you open it.
            </p>
            <label className="block font-bold">
              New email
              <input type="email" required value={newEmail} onChange={(e) => setNewEmail(e.target.value)} className={inputCls} />
            </label>
            <label className="block font-bold">
              Current password
              <input type="password" required value={emailPassword} onChange={(e) => setEmailPassword(e.target.value)} autoComplete="current-password" className={inputCls} />
            </label>
            {modalError && <p className="font-semibold text-rose-600">{modalError}</p>}
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setModal(null)} className={secondaryBtn}>Cancel</button>
              <button type="submit" disabled={busy} className={primaryBtn}>Send confirmation link</button>
            </div>
          </form>
        </Modal>
      )}

      {modal === "password" && (
        <Modal open onClose={() => setModal(null)} title="Change password">
          <form onSubmit={submitPassword} className="space-y-4 text-xs">
            <label className="block font-bold">
              Current password
              <div className="relative mt-1">
                <input
                  type={showOldPassword ? "text" : "password"}
                  required
                  value={oldPassword}
                  onChange={(e) => {
                    setOldPassword(e.target.value);
                    if (modalError) setModalError("");
                  }}
                  autoComplete="current-password"
                  className={cn(
                    inputCls,
                    "mt-0 pr-10",
                    modalError.includes("different from your current password") && "border-rose-400 ring-1 ring-rose-400 focus:border-rose-500"
                  )}
                />
                <button
                  type="button"
                  onClick={() => setShowOldPassword((s) => !s)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-neutral-400 hover:text-neutral-600 dark:hover:text-neutral-200 transition-colors cursor-pointer"
                  aria-label={showOldPassword ? "Hide current password" : "Show current password"}
                >
                  {showOldPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </label>
            <label className="block font-bold">
              New password
              <div className="relative mt-1">
                <input
                  type={showNewPassword ? "text" : "password"}
                  required
                  value={newPassword}
                  onChange={(e) => {
                    setNewPassword(e.target.value);
                    if (modalError) setModalError("");
                  }}
                  autoComplete="new-password"
                  className={cn(
                    inputCls,
                    "mt-0 pr-10",
                    (modalError.includes("different from your current password") || modalError.includes("needs:")) &&
                      "border-rose-400 ring-1 ring-rose-400 focus:border-rose-500"
                  )}
                />
                <button
                  type="button"
                  onClick={() => setShowNewPassword((s) => !s)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-neutral-400 hover:text-neutral-600 dark:hover:text-neutral-200 transition-colors cursor-pointer"
                  aria-label={showNewPassword ? "Hide new password" : "Show new password"}
                >
                  {showNewPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </label>
            <PasswordChecklist password={newPassword} context={{ email: user?.email, name: user?.fullName }} />
            <label className="block font-bold">
              Confirm new password
              <div className="relative mt-1">
                <input
                  type={showConfirmPassword ? "text" : "password"}
                  required
                  value={confirmPassword}
                  onChange={(e) => {
                    setConfirmPassword(e.target.value);
                    if (modalError) setModalError("");
                  }}
                  autoComplete="new-password"
                  className={cn(
                    inputCls,
                    "mt-0 pr-10",
                    modalError.includes("don't match") && "border-rose-400 ring-1 ring-rose-400 focus:border-rose-500"
                  )}
                />
                <button
                  type="button"
                  onClick={() => setShowConfirmPassword((s) => !s)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-neutral-400 hover:text-neutral-600 dark:hover:text-neutral-200 transition-colors cursor-pointer"
                  aria-label={showConfirmPassword ? "Hide confirm password" : "Show confirm password"}
                >
                  {showConfirmPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </label>
            {modalError && (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-xl bg-rose-50 p-2.5 text-xs font-semibold text-rose-700 dark:bg-rose-500/10 dark:text-rose-300"
              >
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-500" aria-hidden="true" />
                <span>{modalError}</span>
              </div>
            )}
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setModal(null)} className={secondaryBtn}>Cancel</button>
              <button type="submit" disabled={busy} className={primaryBtn}>Change password</button>
            </div>
          </form>
        </Modal>
      )}

      {modal === "close" && (
        <Modal open onClose={() => setModal(null)} title="Close your account">
          <form onSubmit={submitClose} className="space-y-4 text-xs">
            <p className="text-neutral-600 dark:text-neutral-300">
              This can&apos;t be undone from here. Records we must keep by law stay on file; everything else stops.
            </p>
            <label className="block font-bold">
              Why are you leaving? (optional)
              <input value={closeReason} maxLength={500} onChange={(e) => setCloseReason(e.target.value)} className={inputCls} />
            </label>
            <label className="block font-bold">
              Password
              <input type="password" required value={closePassword} onChange={(e) => setClosePassword(e.target.value)} autoComplete="current-password" className={inputCls} />
            </label>
            {modalError && <p className="font-semibold text-rose-600">{modalError}</p>}
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setModal(null)} className={secondaryBtn}>Cancel</button>
              <button type="submit" disabled={busy} className="rounded-xl bg-rose-700 px-4 py-2 text-xs font-bold text-white disabled:opacity-50">
                Close account
              </button>
            </div>
          </form>
        </Modal>
      )}

      {modal === "delete" && (
        <Modal open onClose={() => setModal(null)} title="Delete your account and data">
          <form onSubmit={submitDelete} className="space-y-4 text-xs">
            <p className="text-neutral-600 dark:text-neutral-300">
              Your personal data is erased for good and you won&apos;t be able to sign in again. Records we must keep by
              law stay on file without your name, email or phone.
            </p>
            <label className="block font-bold">
              Why are you leaving? (optional)
              <input value={closeReason} maxLength={500} onChange={(e) => setCloseReason(e.target.value)} className={inputCls} />
            </label>
            <label className="block font-bold">
              Password
              <input type="password" required value={closePassword} onChange={(e) => setClosePassword(e.target.value)} autoComplete="current-password" className={inputCls} />
            </label>
            <label className="block font-bold">
              Type DELETE to confirm
              <input required value={deleteConfirm} onChange={(e) => setDeleteConfirm(e.target.value)} autoComplete="off" className={inputCls} />
            </label>
            {modalError && <p className="font-semibold text-rose-600">{modalError}</p>}
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setModal(null)} className={secondaryBtn}>Cancel</button>
              <button
                type="submit"
                disabled={busy || deleteConfirm.trim().toUpperCase() !== "DELETE"}
                className="rounded-xl bg-rose-700 px-4 py-2 text-xs font-bold text-white disabled:opacity-50"
              >
                Delete for good
              </button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}
