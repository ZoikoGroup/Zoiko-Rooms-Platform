// @vitest-environment jsdom
import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { Send } from "lucide-react";
import { SupportCaseRow, type SupportCaseRowItem } from "@/components/user/SupportCaseRow";

const STATUS = { label: "Submitted", badgeCls: "bg-indigo-50", icon: Send };
const ITEM: SupportCaseRowItem = { id: "ZR-SUP-10005", t: "Payment record mismatch", link: "A recent transaction", st: "submitted", upd: "3 h ago" };

function renderRow(over: Partial<SupportCaseRowItem> = {}, variant: "home" | "list" = "home", onOpen = vi.fn()) {
  render(<ul><SupportCaseRow item={{ ...ITEM, ...over }} status={STATUS} variant={variant} onOpen={onOpen} /></ul>);
  return onOpen;
}

describe("support case row alignment (BUG-007)", () => {
  it("puts the status pill and the View Case button on the same line, in one centred row", () => {
    renderRow();
    const row = screen.getByTestId("case-first-line-right");
    expect(row.className).toContain("items-center");
    expect(row.contains(screen.getByText("Submitted"))).toBe(true);
    expect(row.contains(screen.getByRole("button", { name: "View Case" }))).toBe(true);
  });

  it("keeps 'Updated ...' OUT of that row, on the line below (it used to push the button down)", () => {
    renderRow();
    const row = screen.getByTestId("case-first-line-right");
    expect(row.contains(screen.getByText(/Updated 3 h ago/))).toBe(false);
  });

  it("gives the title line and the pill/button line the same height so title, pill and button line up", () => {
    renderRow();
    const left = screen.getByTestId("case-first-line-left");
    const right = screen.getByTestId("case-first-line-right");
    expect(left.className).toContain("min-h-[30px]");
    expect(right.className).toContain("min-h-[30px]");
    expect(left.className).toContain("items-center");
  });

  it("is the same for the home list and the full list", () => {
    renderRow({}, "list");
    expect(screen.getByTestId("case-first-line-right").className).toContain("items-center");
  });

  it("labels the button by status and opens the case", () => {
    const open = renderRow();
    fireEvent.click(screen.getByRole("button", { name: "View Case" }));
    expect(open).toHaveBeenCalledWith("ZR-SUP-10005");
  });

  it.each([
    ["action", "Respond"],
    ["resolved", "View Resolution"],
    ["closed", "View Resolution"],
    ["inreview", "View Case"],
  ] as const)("a %s case shows '%s'", (st, label) => {
    renderRow({ st });
    expect(screen.getByRole("button", { name: label })).toBeInTheDocument();
  });

  it("shows the id, the title and what it is about", () => {
    renderRow();
    expect(screen.getByText("#ZR-SUP-10005")).toBeInTheDocument();
    expect(screen.getByText("Payment record mismatch")).toBeInTheDocument();
    expect(screen.getByText("A recent transaction")).toBeInTheDocument();
  });
});
