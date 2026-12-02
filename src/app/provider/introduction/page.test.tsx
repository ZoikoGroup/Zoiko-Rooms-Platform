// @vitest-environment jsdom
import { Suspense } from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, act } from "@testing-library/react";
import ProviderIntroductionPage from "@/app/provider/introduction/page";
import { ApiError } from "@/lib/api-client";

vi.mock("@/lib/provider-introduction", async (orig) => ({
  ...(await orig<typeof import("@/lib/provider-introduction")>()),
  redeemIntroduction: vi.fn(),
}));
vi.mock("@/components/ui/Logo", () => ({ Logo: () => <span>logo</span> }));
vi.mock("@/components/ui/ThemeToggle", () => ({ ThemeToggle: () => null }));

import { redeemIntroduction } from "@/lib/provider-introduction";

async function show(params: { token?: string; ref?: string }) {
  const promise = Promise.resolve(params);
  await act(async () => {
    render(
      <Suspense fallback={<p>loading</p>}>
        <ProviderIntroductionPage searchParams={promise} />
      </Suspense>,
    );
  });
}

beforeEach(() => vi.clearAllMocks());

describe("ProviderIntroductionPage", () => {
  it("does not use the one-time link up just by being opened", async () => {
    await show({ token: "t".repeat(30), ref: "prov_1" });
    expect(screen.getByRole("button", { name: /view the introduction/i })).toBeInTheDocument();
    expect(redeemIntroduction).not.toHaveBeenCalled(); // an email scanner visiting the link changes nothing
  });

  it("shows only the fields the renter chose, and says the link is now used", async () => {
    vi.mocked(redeemIntroduction).mockResolvedValue({ name: "Test Renter", email: "r@example.test" });
    await show({ token: "t".repeat(30), ref: "prov_1" });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /view the introduction/i }));
    });
    expect(redeemIntroduction).toHaveBeenCalledWith("t".repeat(30), "prov_1");
    expect(await screen.findByText("Test Renter")).toBeInTheDocument();
    expect(screen.getByText("r@example.test")).toBeInTheDocument();
    expect(screen.queryByText("Phone")).toBeNull();
    expect(screen.getByText(/has now been used/i)).toBeInTheDocument();
    expect(screen.getByText(/does not handle rent or deposits/i)).toBeInTheDocument();
  });

  it("shows a plain message for a used or invalid link", async () => {
    vi.mocked(redeemIntroduction).mockRejectedValue(new ApiError(403, "This introduction link is not valid."));
    await show({ token: "t".repeat(30), ref: "prov_1" });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /view the introduction/i }));
    });
    expect(await screen.findByRole("alert")).toHaveTextContent(/not valid/i);
  });

  it("asks for the email link when the address is missing its token", async () => {
    await show({});
    expect(screen.getByRole("alert")).toHaveTextContent(/missing information/i);
    expect(screen.queryByRole("button", { name: /view the introduction/i })).toBeNull();
  });
});
