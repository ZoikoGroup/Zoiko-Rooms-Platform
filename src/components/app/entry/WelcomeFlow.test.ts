import { describe, expect, it } from "vitest";
import { registerHrefForRole } from "./WelcomeFlow";

describe("registerHrefForRole", () => {
  it("sends landlords to their workspace after registering", () => {
    expect(registerHrefForRole("lister")).toBe("/account/register?next=%2Faccount%2Fhost");
  });
  it("sends renters to the normal home", () => {
    expect(registerHrefForRole("renter")).toBe("/account/register");
  });
});
