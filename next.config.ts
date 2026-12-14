import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Lets multiple `next dev` instances run from this same checkout at once
  // (e.g. one per port for manual multi-account testing) -- Next.js's
  // dev-server lock is keyed per distDir, not per port, so without this a
  // second instance refuses to start with "Another next dev server is
  // already running." Set NEXT_DIST_DIR when starting a second instance;
  // omitted, this falls back to the normal ".next" directory.
  distDir: process.env.NEXT_DIST_DIR || ".next",
  // No Next.js dev indicator ("N" button / Route Info panel) in local development: it
  // sat over the app's chat box when testing on a phone. Production never shows it.
  devIndicators: false,
  images: {
    remotePatterns: [
      {
        protocol: "https",
        hostname: "images.unsplash.com",
      },
    ],
  },
};

export default nextConfig;
