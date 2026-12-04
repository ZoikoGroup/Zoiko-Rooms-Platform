import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getTheme, getThemePreference, setThemePreference, toggleTheme } from "@/lib/theme";

function mockSystem(dark: boolean) {
  vi.stubGlobal("matchMedia", (q: string) => ({
    matches: dark && q.includes("dark"),
    media: q,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
}

describe("theme preference", () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.setAttribute("data-theme", "light");
  });
  afterEach(() => vi.unstubAllGlobals());

  it("defaults to light", () => {
    mockSystem(true);
    expect(getThemePreference()).toBe("light");
    expect(getTheme()).toBe("light");
  });

  it("System follows the device setting", () => {
    mockSystem(true);
    setThemePreference("system");
    expect(getThemePreference()).toBe("system");
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    mockSystem(false);
    expect(getTheme()).toBe("light");
  });

  it("Dark and Light are fixed, and the quick toggle flips what is on screen", () => {
    mockSystem(false);
    setThemePreference("dark");
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    expect(toggleTheme()).toBe("light");
    expect(getThemePreference()).toBe("light");
  });
});
