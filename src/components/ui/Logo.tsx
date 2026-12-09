"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { apiClientFetch } from "@/lib/api-client";
import { LOGO_UPDATED_EVENT } from "@/lib/branding";

const DEFAULT_LOGO = "/logo.webp";

interface LogoProps {
  src?: string;
  href?: string;
  variant?: "dark" | "light";
  className?: string;
  imgClassName?: string;
  /**
   * Load the custom logo set in admin settings. Only for admin pages: the branding
   * endpoint needs an admin sign-in, so customer pages (and the Android app) would
   * just get a 401 on every page and show the default logo anyway.
   */
  adminBranding?: boolean;
}

export function Logo({ src, href = "/", variant = "dark", className, imgClassName, adminBranding = false }: LogoProps) {
  const [storedLogo, setStoredLogo] = useState("");

  useEffect(() => {
    if (src || !adminBranding) return;

    function fetchLogo() {
      apiClientFetch<{ logoUrl: string }>("/api/settings/branding")
        .then((b) => setStoredLogo(b.logoUrl))
        .catch(() => setStoredLogo(""));
    }

    fetchLogo();
    window.addEventListener(LOGO_UPDATED_EVENT, fetchLogo);
    return () => window.removeEventListener(LOGO_UPDATED_EVENT, fetchLogo);
  }, [src, adminBranding]);

  const resolvedSrc = src || storedLogo || DEFAULT_LOGO;

  return (
    // variant="light" is for dark (navy) panels, and the default logo in dark mode: the
    // logo's navy lettering sits on a white backing there, so it stays readable.
    <Link
      href={href}
      className={`inline-flex items-center ${
        variant === "light" ? "rounded-xl bg-white px-2.5 py-1.5 shadow-sm" : "dark:rounded-lg dark:bg-white dark:px-2 dark:py-1"
      } ${className ?? ""}`}
    >
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={resolvedSrc} alt="Zoiko Rooms" className={imgClassName ?? "h-9 w-auto object-contain"} />
    </Link>
  );
}
