// @vitest-environment jsdom
import { Suspense } from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, act } from "@testing-library/react";
import ProviderAgreementPage from "@/app/provider/agreement/page";
import { ApiError } from "@/lib/api-client";

vi.mock("@/lib/provider-agreement", () => ({
  viewAgreement: vi.fn(),
  signAgreement: vi.fn(),
  declineAgreement: vi.fn(),
}));
vi.mock("@/components/ui/Logo", () => ({ Logo: () => <span>logo</span> }));
vi.mock("@/components/ui/ThemeToggle", () => ({ ThemeToggle: () => null }));

import { declineAgreement, signAgreement, viewAgreement } from "@/lib/provider-agreement";

const VIEW = { documentText: "REFERRAL SERVICES AGREEMENT\n1. Parties", documentHash: "a".repeat(64), termsVersion: "1", market: "GB" };

async function show(params: { token?: string }) {
  const promise = Promise.resolve(params);
  await act(async () => {
    render(
      <Suspense fallback={<p>loading</p>}>
        <ProviderAgreementPage searchParams={promise} />
      </Suspense>,
    );
  });
}

function fill(name: string, accept: boolean) {
  fireEvent.change(screen.getByLabelText(/your full legal name/i), { target: { value: name } });
  if (accept) fireEvent.click(screen.getByRole("checkbox"));
}

beforeEach(() => vi.clearAllMocks());

describe("ProviderAgreementPage", () => {
  it("shows the exact agreement text and keeps Sign disabled until name and acceptance are given", async () => {
    vi.mocked(viewAgreement).mockResolvedValue(VIEW);
    await show({ token: "t".repeat(30) });
    expect(await screen.findByLabelText("Agreement text")).toHaveTextContent("REFERRAL SERVICES AGREEMENT");
    const sign = screen.getByRole("button", { name: /sign the agreement/i });
    expect(sign).toBeDisabled();
    fill("Alex", true); // accepted, but one word is not a full name
    expect(sign).toBeDisabled();
    fill("Alex Morgan", false); // full name and still accepted
    expect(sign).toBeEnabled();
    fireEvent.click(screen.getByRole("checkbox")); // withdraw the acceptance
    expect(sign).toBeDisabled();
  });

  it("sends the typed name, acceptance and the hash of the text that was shown", async () => {
    vi.mocked(viewAgreement).mockResolvedValue(VIEW);
    vi.mocked(signAgreement).mockResolvedValue();
    await show({ token: "t".repeat(30) });
    await screen.findByLabelText("Agreement text");
    fill("Alex Morgan", true);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /sign the agreement/i }));
    });
    expect(signAgreement).toHaveBeenCalledWith("t".repeat(30), {
      typedName: "Alex Morgan", accepted: true, documentHash: "a".repeat(64),
    });
    expect(await screen.findByText(/your agreement is signed/i)).toBeInTheDocument();
    expect(screen.getByText(/no renter details are shared until you are verified/i)).toBeInTheDocument();
  });

  it("shows the server's refusal and lets the provider try again", async () => {
    vi.mocked(viewAgreement).mockResolvedValue(VIEW);
    vi.mocked(signAgreement).mockRejectedValue(new ApiError(409, "The agreement changed since you opened it. Please reload and read it again."));
    await show({ token: "t".repeat(30) });
    await screen.findByLabelText("Agreement text");
    fill("Alex Morgan", true);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /sign the agreement/i }));
    });
    expect(await screen.findByRole("alert")).toHaveTextContent(/changed since you opened it/i);
    expect(screen.getByRole("button", { name: /sign the agreement/i })).toBeInTheDocument();
  });

  it("declining shares nothing and says so", async () => {
    vi.mocked(viewAgreement).mockResolvedValue(VIEW);
    vi.mocked(declineAgreement).mockResolvedValue();
    await show({ token: "t".repeat(30) });
    await screen.findByLabelText("Agreement text");
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /decline/i }));
    });
    expect(declineAgreement).toHaveBeenCalledWith("t".repeat(30));
    expect(await screen.findByText(/nothing has been shared with the renter/i)).toBeInTheDocument();
  });

  it("explains an expired or invalid link and shows no form", async () => {
    vi.mocked(viewAgreement).mockRejectedValue(new ApiError(410, "This signing link has expired. Ask Zoiko Rooms to send a new one."));
    await show({ token: "t".repeat(30) });
    expect(await screen.findByRole("alert")).toHaveTextContent(/has expired/i);
    expect(screen.queryByRole("button", { name: /sign the agreement/i })).toBeNull();
  });

  it("asks for the email link when the address has no token", async () => {
    await show({});
    expect(screen.getByRole("alert")).toHaveTextContent(/missing its token/i);
    expect(viewAgreement).not.toHaveBeenCalled();
  });
});
