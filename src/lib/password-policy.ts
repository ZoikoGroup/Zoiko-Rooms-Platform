/**
 * Password strength rules for a password somebody CHOOSES (registering, resetting, changing). The same rules, in the same
 * words, as the server (backend/app/core/password_policy.py): the page shows them live so nobody is surprised, and the
 * server is the one that enforces them. Keep the two in step.
 */
export interface PasswordCheck {
  id: string;
  /** What a good password has, in plain words. */
  label: string;
  ok: boolean;
}

// The letters-only core of very common passwords; "Password123!", "P@ssw0rd" and "Welcome2026#" reduce to these.
const COMMON_CORES = [
  "password", "passw", "pass", "passwd", "pwd", "qwerty", "qwertyuiop", "asdfgh", "asdfghjkl", "zxcvbn", "zxcvbnm",
  "welcome", "admin", "administrator", "letmein", "iloveyou", "abc", "abcdef", "monkey", "dragon", "master", "login",
  "sunshine", "princess", "football", "baseball", "superman", "batman", "trustno", "shadow", "michael", "jennifer",
  "changeme", "test", "tester", "testing", "guest", "user", "hello", "secret", "freedom", "whatever", "starwars",
  "zoiko", "zoikorooms", "zoikorealty", "rooms", "rental", "rentals",
];
const COMMON_NUMERIC = ["12345678", "123456789", "1234567890", "11111111", "00000000", "87654321", "12341234"];
const LEET: Record<string, string> = { "@": "a", "4": "a", "0": "o", "1": "l", "3": "e", $: "s", "5": "s", "7": "t" };

export const MIN_LENGTH = 8;
export const MAX_BYTES = 72;

function lettersOnly(text: string): string {
  return text.replace(/[^a-z]/g, "");
}

export interface PasswordContext {
  email?: string;
  name?: string;
}

function isCommon(lowered: string): boolean {
  if (COMMON_NUMERIC.includes(lowered)) return true;
  const core = lettersOnly(lowered.replace(/[@4013$57]/g, (c) => LEET[c] ?? c));
  return COMMON_CORES.some((w) => core === w || (core.startsWith(w) && core.length - w.length <= 3));
}

function containsPersonal(lowered: string, ctx: PasswordContext): boolean {
  const local = lettersOnly(((ctx.email ?? "").split("@")[0] ?? "").toLowerCase());
  const names = (ctx.name ?? "").toLowerCase().split(/[^a-z]+/).filter((t) => t.length >= 4);
  return (local.length >= 4 && lettersOnly(lowered).includes(local)) || names.some((t) => lowered.includes(t));
}

/** Every rule with whether the password meets it. */
export function passwordChecks(password: string, ctx: PasswordContext = {}): PasswordCheck[] {
  const pw = password ?? "";
  const lowered = pw.toLowerCase();
  const bytes = new TextEncoder().encode(pw).length;
  return [
    { id: "length", label: `At least ${MIN_LENGTH} characters`, ok: pw.length >= MIN_LENGTH && bytes <= MAX_BYTES },
    { id: "lower", label: "A lowercase letter", ok: /[a-z]/.test(pw) },
    { id: "upper", label: "An uppercase letter", ok: /[A-Z]/.test(pw) },
    { id: "number", label: "A number", ok: /\d/.test(pw) },
    { id: "symbol", label: "A symbol such as ! ? # $ %", ok: /[^A-Za-z0-9]/.test(pw) },
    { id: "repeat", label: "No character repeated four or more times in a row", ok: !/(.)\1{3,}/.test(pw) },
    { id: "common", label: "Not a very common password", ok: !isCommon(lowered) },
    { id: "personal", label: "Doesn't contain your name or email", ok: !containsPersonal(lowered, ctx) },
  ];
}

/** The rules still not met (empty = strong enough). */
export function passwordProblems(password: string, ctx: PasswordContext = {}): PasswordCheck[] {
  return passwordChecks(password, ctx).filter((c) => !c.ok);
}

export type StrengthLevel = "empty" | "weak" | "fair" | "good" | "strong";

/** A single word for how the password is doing: all rules met = strong. */
export function passwordStrength(password: string, ctx: PasswordContext = {}): { level: StrengthLevel; met: number; total: number } {
  if (!password) return { level: "empty", met: 0, total: 8 };
  const checks = passwordChecks(password, ctx);
  const met = checks.filter((c) => c.ok).length;
  const total = checks.length;
  const level: StrengthLevel = met === total ? "strong" : met >= total - 1 ? "good" : met >= total - 3 ? "fair" : "weak";
  return { level, met, total };
}

/** One sentence for an error line: "Choose a stronger password: add an uppercase letter; add a number." */
export function weakPasswordMessage(password: string, ctx: PasswordContext = {}): string {
  const missing = passwordProblems(password, ctx).map((c) => c.label.charAt(0).toLowerCase() + c.label.slice(1));
  return missing.length ? `Your password needs: ${missing.join("; ")}.` : "";
}
