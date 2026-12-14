import { describe, it, expect } from "vitest";
import { passwordChecks, passwordProblems, passwordStrength, weakPasswordMessage } from "@/lib/password-policy";

const ids = (pw: string, ctx = {}) => passwordProblems(pw, ctx).map((c) => c.id);

describe("password strength guidance (BUG-005)", () => {
  it("a strong password meets every rule", () => {
    expect(passwordProblems("Zr!Strong#2026")).toEqual([]);
    expect(passwordStrength("Zr!Strong#2026").level).toBe("strong");
  });

  it("the BUG-005 example, sssssssss, is weak and says what to add", () => {
    expect(ids("sssssssss")).toEqual(expect.arrayContaining(["upper", "number", "symbol", "repeat"]));
    expect(passwordStrength("sssssssss").level).toBe("weak");
    expect(weakPasswordMessage("sssssssss")).toMatch(/uppercase letter/);
  });

  it("flags each rule on its own", () => {
    expect(ids("Sh0rt!a")).toContain("length");
    expect(ids("alllowercase1!")).toEqual(["upper"]);
    expect(ids("ALLUPPERCASE1!")).toEqual(["lower"]);
    expect(ids("NoNumbersHere!")).toEqual(["number"]);
    expect(ids("NoSymbols12345A")).toEqual(["symbol"]);
    expect(ids("Passsssword1!")).toEqual(expect.arrayContaining(["repeat"]));
  });

  it("catches very common passwords, including look-alike spellings", () => {
    for (const pw of ["Password123!", "P@ssw0rd!", "Welcome2026#", "Qwerty123!"]) expect(ids(pw)).toContain("common");
    expect(ids("12345678")).toContain("common");
    expect(ids("Tr1cky&Horse-Battery")).not.toContain("common");
  });

  it("refuses the person's own name or email name", () => {
    expect(ids("Shreyas366#Strong", { email: "shreyasa366@gmail.com", name: "Shreyas A" })).toContain("personal");
    expect(ids("Zr!Strong#2026", { email: "shreyasa366@gmail.com", name: "Shreyas A" })).not.toContain("personal");
    expect(ids("Zr!Strong#2026", { email: "al@b.test", name: "Al B" })).not.toContain("personal"); // too short to match
  });

  it("lists every rule, in the order shown on the page", () => {
    expect(passwordChecks("").map((c) => c.id)).toEqual(["length", "lower", "upper", "number", "symbol", "repeat", "common", "personal"]);
    expect(passwordStrength("").level).toBe("empty");
    expect(weakPasswordMessage("Zr!Strong#2026")).toBe("");
  });

  it("agrees with the server on the over-long limit", () => {
    expect(ids("Aa1!" + "x".repeat(80))).toContain("length");
  });
});
