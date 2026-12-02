// @vitest-environment jsdom
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { PasswordChecklist } from "@/components/ui/PasswordChecklist";

describe("PasswordChecklist", () => {
  it("shows nothing until the person starts typing", () => {
    const { container } = render(<PasswordChecklist password="" />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows every rule and marks the unmet ones, with a Weak bar, for the BUG-005 password", () => {
    render(<PasswordChecklist password="sssssssss" />);
    expect(screen.getByText("Weak")).toBeInTheDocument();
    expect(screen.getByText(/An uppercase letter/)).toHaveTextContent("(not yet)");
    expect(screen.getByText(/At least 8 characters/)).toHaveTextContent("(done)");
    expect(screen.getAllByRole("listitem")).toHaveLength(8);
  });

  it("says Strong and marks every rule done for a strong password", () => {
    render(<PasswordChecklist password="Zr!Strong#2026" />);
    expect(screen.getByText("Strong")).toBeInTheDocument();
    expect(screen.queryByText(/\(not yet\)/)).toBeNull();
  });

  it("uses the person's name and email to flag a password that contains them", () => {
    render(<PasswordChecklist password="Shreyas366#Strong" context={{ email: "shreyasa366@gmail.com", name: "Shreyas A" }} />);
    expect(screen.getByText(/contain your name or email/)).toHaveTextContent("(not yet)");
  });
});
