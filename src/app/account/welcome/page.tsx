import type { Metadata } from "next";
import { WelcomeFlow } from "@/components/app/entry/WelcomeFlow";

export const metadata: Metadata = {
  title: "Welcome | Zoiko Rooms",
};

/** First-run Welcome, Onboarding and Role selection (client app design 1-3). Public. */
export default function WelcomePage() {
  return <WelcomeFlow />;
}
