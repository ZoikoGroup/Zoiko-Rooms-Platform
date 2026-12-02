import { describe, it, expect } from "vitest";
import { findARoomReturn, safeNextPath } from "@/lib/safe-next";

describe("safeNextPath", () => {
  it("follows account pages and the visitor's own Find a Room search, query string included", () => {
    expect(safeNextPath("/account/host")).toBe("/account/host");
    expect(safeNextPath("/find-a-room")).toBe("/find-a-room");
    expect(safeNextPath("/find-a-room?city=Dallas&resume=interest")).toBe("/find-a-room?city=Dallas&resume=interest");
  });

  it.each([
    null, "", "https://evil.test", "//evil.test", "/\\evil.test", "/find-a-roomx", "/find-a-room/../admin", "/admin",
    "/account/../x://y", "javascript:alert(1)", "/login",
  ])("falls back to the account home for %s", (bad) => {
    expect(safeNextPath(bad as string | null)).toBe(bad === "/find-a-room/../admin" ? "/account" : "/account");
  });
});

describe("findARoomReturn", () => {
  it("keeps the city and filters, adds the resume marker, and survives as a single next value", () => {
    const value = findARoomReturn("?city=Dallas&type=Apartment");
    const next = new URLSearchParams(`next=${value}`).get("next");
    expect(next).toBe("/find-a-room?city=Dallas&type=Apartment&resume=interest");
    expect(safeNextPath(next)).toBe(next);
  });

  it("works with no filters and never doubles the marker", () => {
    expect(new URLSearchParams(`next=${findARoomReturn("")}`).get("next")).toBe("/find-a-room?resume=interest");
    expect(new URLSearchParams(`next=${findARoomReturn("?resume=interest")}`).get("next")).toBe("/find-a-room?resume=interest");
  });
});
