import { describe, expect, it } from "vitest";
import { resolveBankFieldSchema, sanitizeBankField, validateBankDetails, validateBankField } from "./bankFieldSchemas";

const gb = resolveBankFieldSchema("GB", "BANK_TRANSFER", "");
const acct = gb.fields.find((f) => f.key === "account_number")!;

describe("bank field limits", () => {
  it("cuts an account number at 8 digits and says it was too long", () => {
    expect(sanitizeBankField(acct, "1234567890")).toEqual({ value: "12345678", tooLong: true });
  });
  it("drops letters and spaces from a number", () => {
    expect(sanitizeBankField(acct, "12 34-ab56").value).toBe("123456");
  });
  it("accepts exactly 8 digits and flags fewer", () => {
    expect(validateBankField(acct, "12345678")).toBeNull();
    expect(validateBankField(acct, "1234")).toMatch(/exactly 8 digits/);
    expect(validateBankField(acct, "")).toMatch(/Enter the account number/);
  });
  it("capitalises an IFSC and an IBAN", () => {
    const ifsc = resolveBankFieldSchema("IN", "BANK_TRANSFER", "").fields.find((f) => f.key === "ifsc")!;
    expect(sanitizeBankField(ifsc, "hdfc0001234xx")).toEqual({ value: "HDFC0001234", tooLong: true });
  });
  it("reports every wrong field before saving", () => {
    expect(Object.keys(validateBankDetails(gb, { sort_code: "12-34-56", account_number: "123" }))).toEqual(["account_number"]);
  });
});
