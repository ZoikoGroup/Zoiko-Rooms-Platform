/** What is on screen. */
export type Theme = "light" | "dark";
/** What the person chose: a fixed theme, or follow the phone/computer setting. */
export type ThemePreference = Theme | "system";

const THEME_KEY = "zoiko_theme";
export const THEME_UPDATED_EVENT = "zoiko:theme-updated";
const DARK_QUERY = "(prefers-color-scheme: dark)";

export function getThemePreference(): ThemePreference {
  if (typeof window === "undefined") return "light";
  try {
    const saved = window.localStorage.getItem(THEME_KEY);
    return saved === "dark" || saved === "system" ? saved : "light";
  } catch {
    return "light";
  }
}

function systemTheme(): Theme {
  return typeof window !== "undefined" && window.matchMedia?.(DARK_QUERY).matches ? "dark" : "light";
}

export function resolveTheme(pref: ThemePreference): Theme {
  return pref === "system" ? systemTheme() : pref;
}

/** The theme on screen now. */
export function getTheme(): Theme {
  return resolveTheme(getThemePreference());
}

function apply() {
  document.documentElement.setAttribute("data-theme", getTheme());
  window.dispatchEvent(new Event(THEME_UPDATED_EVENT));
}

let systemWatch: MediaQueryList | null = null;
function onSystemChange() {
  if (getThemePreference() === "system") apply();
}

/** Follow the device's light/dark setting while "System" is chosen (safe to call often). */
export function watchSystemTheme() {
  if (typeof window === "undefined" || systemWatch || !window.matchMedia) return;
  systemWatch = window.matchMedia(DARK_QUERY);
  systemWatch.addEventListener("change", onSystemChange);
}

export function setThemePreference(pref: ThemePreference) {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(THEME_KEY, pref);
  } catch {
    /* private mode: applies for this visit only */
  }
  watchSystemTheme();
  apply();
}

/** Choose a fixed theme (the quick sun/moon toggle). */
export function setTheme(theme: Theme) {
  setThemePreference(theme);
}

export function toggleTheme(): Theme {
  const next: Theme = getTheme() === "dark" ? "light" : "dark";
  setTheme(next);
  return next;
}

export const THEME_INLINE_SCRIPT = `(function(){try{var t=localStorage.getItem("${THEME_KEY}");if(t==="system"){var m=window.matchMedia("${DARK_QUERY}");t=m.matches?"dark":"light";m.addEventListener("change",function(e){if(localStorage.getItem("${THEME_KEY}")==="system"){document.documentElement.setAttribute("data-theme",e.matches?"dark":"light");window.dispatchEvent(new Event("${THEME_UPDATED_EVENT}"))}})}if(t==="dark")document.documentElement.setAttribute("data-theme","dark")}catch(e){}})()`;
