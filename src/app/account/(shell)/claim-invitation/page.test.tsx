// @vitest-environment jsdom
import { Suspense } from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, act } from "@testing-library/react";
import ClaimInvitationPage from "@/app/account/(shell)/claim-invitation/page";

vi.mock("@/lib/external-rooms-admin", async (orig) => ({
  ...(await orig<typeof import("@/lib/external-rooms-admin")>()),
  claimInvitedRoom: vi.fn(),
}));

import { claimInvitedRoom } from "@/lib/external-rooms-admin";

async function show(params: { token?: string }) {
  const promise = Promise.resolve(params);
  await act(async () => {
    render(
      <Suspense fallback={<p>loading</p>}>
        <ClaimInvitationPage searchParams={promise} />
      </Suspense>,
    );
  });
}

beforeEach(() => vi.clearAllMocks());

describe("ClaimInvitationPage", () => {
  it("starts a draft listing from the link and points to the host's listings", async () => {
    vi.mocked(claimInvitedRoom).mockResolvedValue({ listingId: "L1", slug: "room-in-palmer", state: "DRAFT" });
    await show({ token: "t.k" });
    expect(await screen.findByText(/now a draft listing in your account/i)).toBeInTheDocument();
    expect(claimInvitedRoom).toHaveBeenCalledWith("t.k");
    expect(screen.getByRole("link", { name: /go to my listings/i })).toHaveAttribute("href", "/account/host/listings");
    expect(screen.getByText(/isn't shown in search and stays unverified/i)).toBeInTheDocument();
  });

  it("says plainly when it cannot start the listing", async () => {
    vi.mocked(claimInvitedRoom).mockRejectedValue(new Error("This room has already been claimed."));
    await show({ token: "t.k" });
    expect(await screen.findByRole("alert")).toHaveTextContent(/already been claimed/i);
  });

  it("explains a link with no token and calls nothing", async () => {
    await show({});
    expect(await screen.findByRole("alert")).toHaveTextContent(/missing its token/i);
    expect(claimInvitedRoom).not.toHaveBeenCalled();
  });
});
