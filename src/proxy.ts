import { NextRequest, NextResponse } from "next/server";

const ADMIN_AUTH_COOKIE = "zoiko_admin_token";
const USER_AUTH_COOKIE = "zoiko_user_token";

// The USER area signs in at its own pages, which must stay reachable while signed out.
const PUBLIC_ACCOUNT_PATHS = [
  "/account/login",
  "/account/register",
  "/account/forgot-password",
  "/account/reset-password",
  "/account/confirm-email",
  // ZR-AUTHORITY-002: owners / landlords confirm without an account.
  "/account/authority-confirmation",
  // First-run Welcome / Onboarding / Role selection in the app (client design 1-3).
  "/account/welcome",
];

// Local dev only: when two `next dev` instances run on separate ports (one for
// Admin/Super Admin, one for the customer app), APP_PORT_MODE pins each port to
// its own area entirely -- so visiting the bare root on the "customer" port can
// never show the admin dashboard just because an admin cookie exists in the same
// browser, and vice versa. Unset in production, where there's only one deployment.
const APP_PORT_MODE = process.env.APP_PORT_MODE;

export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;
  const isAccountPath = pathname === "/account" || pathname.startsWith("/account/");

  if (APP_PORT_MODE === "customer" && !isAccountPath) {
    return NextResponse.redirect(new URL("/account/login", request.url));
  }
  if (APP_PORT_MODE === "admin" && isAccountPath) {
    return NextResponse.redirect(new URL("/login", request.url));
  }

  // Two independent sessions live side by side: /account is gated on the user cookie,
  // everything else in the matcher stays gated on the admin cookie exactly as before.
  // Neither cookie can satisfy the other area's guard.
  if (pathname === "/account" || pathname.startsWith("/account/")) {
    if (PUBLIC_ACCOUNT_PATHS.some((p) => pathname === p || pathname.startsWith(`${p}/`))) {
      return NextResponse.next();
    }
    if (!request.cookies.get(USER_AUTH_COOKIE)) {
      // Keep where the person was going (path and query), so sign-in returns there
      // (Capacitor guide 8.4/8.6: protected app links, "Apply to rent" from a public room).
      const login = new URL("/account/login", request.url);
      if (pathname !== "/account") login.searchParams.set("next", `${pathname}${request.nextUrl.search}`);
      return NextResponse.redirect(login);
    }
    return NextResponse.next();
  }

  if (!request.cookies.get(ADMIN_AUTH_COOKIE)) {
    return NextResponse.redirect(new URL("/login", request.url));
  }

  return NextResponse.next();
}

export const config = {
  matcher: [
    "/",
    "/bookings/:path*",
    "/guests/:path*",
    "/properties/:path*",
    "/payments/:path*",
    "/reviews/:path*",
    "/team/:path*",
    "/settings/:path*",
    "/trust-safety/:path*",
    "/finance/:path*",
    "/leasing/:path*",
    "/occupancy/:path*",
    "/account",
    "/account/:path*",
  ],
};