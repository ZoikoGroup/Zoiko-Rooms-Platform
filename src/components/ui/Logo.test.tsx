import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const apiClientFetch = vi.fn();
vi.mock("@/lib/api-client", () => ({ apiClientFetch: (...args: unknown[]) => apiClientFetch(...args) }));

import { Logo } from "./Logo";

describe("Logo", () => {
  beforeEach(() => apiClientFetch.mockReset());

  it("does not call the admin-only branding endpoint on customer pages", () => {
    render(<Logo href="/account" />);
    expect(apiClientFetch).not.toHaveBeenCalled();
    expect(screen.getByAltText("Zoiko Rooms")).toHaveAttribute("src", "/logo.webp");
  });

  it("loads the custom logo on admin pages", async () => {
    apiClientFetch.mockResolvedValue({ logoUrl: "/custom.png" });
    render(<Logo adminBranding />);
    expect(apiClientFetch).toHaveBeenCalledWith("/api/settings/branding");
    await waitFor(() => expect(screen.getByAltText("Zoiko Rooms")).toHaveAttribute("src", "/custom.png"));
  });
});
