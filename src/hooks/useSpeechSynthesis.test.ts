import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { useSpeechSynthesis } from "./useSpeechSynthesis";

/**
 * Android app WebViews (the Zoiko Rooms Android app) have no window.speechSynthesis,
 * and neither does jsdom. The hook used to call speechSynthesis.cancel() anyway, which
 * threw and crashed every page that shows the chat panel.
 */
describe("useSpeechSynthesis without speech support", () => {
  afterEach(() => {
    delete (window as { speechSynthesis?: unknown }).speechSynthesis;
  });

  it("reports no support and does not throw on stop or unmount", () => {
    expect("speechSynthesis" in window).toBe(false);
    const { result, unmount } = renderHook(() => useSpeechSynthesis());

    expect(result.current.isSupported).toBe(false);
    expect(() => act(() => result.current.stop())).not.toThrow();
    expect(() => act(() => result.current.speak("m1", "Hello"))).not.toThrow();
    expect(() => unmount()).not.toThrow();
  });

  it("still cancels speech where the browser supports it", () => {
    const cancel = vi.fn();
    Object.defineProperty(window, "speechSynthesis", {
      value: { cancel, speak: vi.fn() },
      configurable: true,
      writable: true,
    });
    const { result, unmount } = renderHook(() => useSpeechSynthesis());

    act(() => result.current.stop());
    expect(cancel).toHaveBeenCalledTimes(1);
    unmount();
    expect(cancel).toHaveBeenCalledTimes(2);
  });
});
