"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { apiClientFetch } from "@/lib/api-client";
import { LOGO_UPDATED_EVENT } from "@/lib/branding";

const DEFAULT_LOGO = "/logo.webp";

interface LogoProps {
  src?: string;
  href?: string;
  variant?: "dark" | "light";
  className?: string;
  imgClassName?: string;
}

export function Logo({ src, href = "/", className, imgClassName }: LogoProps) {
  const [storedLogo, setStoredLogo] = useState("");
  const pathname = usePathname() ?? "";
  // The saved logo comes from an admin-only endpoint, so customer pages (which are never allowed to call it)
  // skip the request and use the default logo instead of logging a 401 on every page.
  const customerArea = /^\/(account|provider|find-a-room|listings|unsubscribe)(\/|$)/.test(pathname);

  useEffect(() => {
    if (src || customerArea) return;

    function fetchLogo() {
      apiClientFetch<{ logoUrl: string }>("/api/settings/branding")
        .then((b) => setStoredLogo(b.logoUrl))
        .catch(() => setStoredLogo(""));
    }

    fetchLogo();
    window.addEventListener(LOGO_UPDATED_EVENT, fetchLogo);
    return () => window.removeEventListener(LOGO_UPDATED_EVENT, fetchLogo);
  }, [src, customerArea]);

  const resolvedSrc = src || storedLogo || DEFAULT_LOGO;

  return (
    <Link href={href} className={`inline-flex items-center ${className ?? ""}`}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={resolvedSrc} alt="Zoiko Rooms" className={imgClassName ?? "h-9 w-auto object-contain"} />
    </Link>
  );
}
