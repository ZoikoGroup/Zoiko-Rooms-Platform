// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { useObjectUrls } from "@/lib/use-object-urls";

let counter = 0;
const created: string[] = [];
const revoked: string[] = [];

beforeEach(() => {
  counter = 0;
  created.length = 0;
  revoked.length = 0;
  vi.stubGlobal("URL", {
    ...URL,
    createObjectURL: () => {
      const url = `blob:test/${++counter}`;
      created.push(url);
      return url;
    },
    revokeObjectURL: (url: string) => revoked.push(url),
  });
});
afterEach(() => vi.unstubAllGlobals());

const photo = () => new Blob(["x"], { type: "image/jpeg" });

describe("preview addresses for the identity photos", () => {
  it("keeps the document's preview alive when the selfie is added (the broken-image bug)", () => {
    const { result } = renderHook(() => useObjectUrls<"document" | "selfie">());
    act(() => result.current[1]("document", photo()));
    const documentUrl = result.current[0].document;
    act(() => result.current[1]("selfie", photo()));
    expect(result.current[0].document).toBe(documentUrl);
    expect(result.current[0].selfie).toBeDefined();
    expect(revoked).not.toContain(documentUrl); // still on screen, so it must not be revoked
    expect(revoked).toHaveLength(0);
  });

  it("revokes only the picture that is replaced when someone retakes it", () => {
    const { result } = renderHook(() => useObjectUrls<"document" | "selfie">());
    act(() => result.current[1]("document", photo()));
    act(() => result.current[1]("selfie", photo()));
    const [documentUrl, selfieUrl] = [result.current[0].document, result.current[0].selfie];
    act(() => result.current[1]("selfie", photo()));
    expect(revoked).toEqual([selfieUrl]);
    expect(result.current[0].document).toBe(documentUrl);
    expect(result.current[0].selfie).not.toBe(selfieUrl);
  });

  it("releases everything still held when the screen is left", () => {
    const { result, unmount } = renderHook(() => useObjectUrls<"document" | "selfie">());
    act(() => result.current[1]("document", photo()));
    act(() => result.current[1]("selfie", photo()));
    const held = [result.current[0].document, result.current[0].selfie];
    unmount();
    expect([...revoked].sort()).toEqual([...(held as string[])].sort());
  });
});
