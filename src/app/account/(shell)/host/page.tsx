"use client";

import { AppViewSwitch } from "@/components/app/AppViewSwitch";
import { ListerDashboard } from "@/components/app/lister/ListerDashboard";
import { HostingPropertiesManager } from "@/components/user/HostingPropertiesManager";

export default function HostPage() {
  return <AppViewSwitch app={<ListerDashboard />} desktop={<HostingPropertiesManager />} />;
}
