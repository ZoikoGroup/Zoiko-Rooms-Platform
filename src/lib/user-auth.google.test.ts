import { describe, it, expect } from "vitest";
import { googleErrorMessage, googleSignInUrl } from "@/lib/user-auth";

describe("Sign in with Google (frontend side)", () => {
  it("starts on the backend and carries where the visitor was going", () => {
    expect(googleSignInUrl(null)).toMatch(/\/api\/users\/oauth\/google\/start$/);
    const url = googleSignInUrl("/find-a-room?city=Phoenix&resume=interest");
    expect(url).toContain("/api/users/oauth/google/start?next=");
    expect(decodeURIComponent(url.split("next=")[1])).toBe("/find-a-room?city=Phoenix&resume=interest");
  });

  it("turns each failure code into a plain message, and an unknown one into a safe default", () => {
    expect(googleErrorMessage(null)).toBe("");
    expect(googleErrorMessage("google_not_configured")).toMatch(/not set up yet/i);
    expect(googleErrorMessage("google_denied")).toMatch(/cancelled/i);
    expect(googleErrorMessage("email_not_verified")).toMatch(/not verified/i);
    expect(googleErrorMessage("something_new")).toMatch(/could not sign you in with Google/i);
  });
});
