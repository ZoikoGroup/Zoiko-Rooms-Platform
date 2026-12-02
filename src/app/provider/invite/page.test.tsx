// @vitest-environment jsdom
import { Suspense } from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, act } from "@testing-library/react";
import ProviderInvitePage from "@/app/provider/invite/page";

vi.mock("@/components/ui/Logo", () => ({ Logo: () => <span>logo</span> }));
vi.mock("@/components/ui/ThemeToggle", () => ({ ThemeToggle: () => null }));
vi.mock("@/lib/external-rooms-admin", async (orig) => ({
  ...(await orig<typeof import("@/lib/external-rooms-admin")>()),
  getInvitation: vi.fn(),
  optOutOfInvitations: vi.fn(),
}));

import { getInvitation, optOutOfInvitations, type InvitationView } from "@/lib/external-rooms-admin";

const VIEW: InvitationView = {
  status: "ACTIVE", area: "Dallas, TX", roomType: "Apartment", rentText: "USD 2,020 / month",
  senderEntity: "Zoiko Realty Group Inc.", privacyUrl: "https://www.zoikorooms.com/privacy",
};

async function show(params: { token?: string; action?: string }) {
  const promise = Promise.resolve(params);
  await act(async () => {
    render(
      <Suspense fallback={<p>loading</p>}>
        <ProviderInvitePage searchParams={promise} />
      </Suspense>,
    );
  });
}

beforeEach(() => vi.clearAllMocks());

describe("ProviderInvitePage", () => {
  it("shows only the area, room type and rent, with the commercial terms and no verified claim", async () => {
    vi.mocked(getInvitation).mockResolvedValue(VIEW);
    await show({ token: "t.k" });
    expect(await screen.findByText("Dallas, TX")).toBeInTheDocument();
    expect(screen.getByText(/Zoiko Realty Group Inc\./)).toBeInTheDocument();
    expect(screen.getByText(/no rental commission and does not collect rent/i)).toBeInTheDocument();
    expect(screen.getByText(/creating an account is not verification/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Create a host account" })).toHaveAttribute("href", "/account/register?next=/account/host");
    expect(screen.queryByText(/property verified|approved by zoiko|partnered/i)).toBeNull();
  });

  it("opting out needs a deliberate click and then confirms", async () => {
    vi.mocked(getInvitation).mockResolvedValue(VIEW);
    vi.mocked(optOutOfInvitations).mockResolvedValue({ ...VIEW, status: "OPTED_OUT" });
    await show({ token: "t.k", action: "opt-out" });
    const button = await screen.findByRole("button", { name: /opt out of contact/i });
    expect(optOutOfInvitations).not.toHaveBeenCalled();
    await act(async () => {
      fireEvent.click(button);
    });
    expect(optOutOfInvitations).toHaveBeenCalledWith("t.k");
    expect(await screen.findByText(/won't be contacted by zoiko rooms again/i)).toBeInTheDocument();
  });

  it("shows a clear message for a missing link", async () => {
    await show({});
    expect(await screen.findByRole("alert")).toHaveTextContent(/missing its token/i);
    expect(getInvitation).not.toHaveBeenCalled();
  });

  it("shows a clear message for an expired or invalid link", async () => {
    vi.mocked(getInvitation).mockRejectedValue(new Error("This link has expired."));
    await show({ token: "old" });
    expect(await screen.findByRole("alert")).toHaveTextContent(/expired|isn't valid/i);
  });
});
