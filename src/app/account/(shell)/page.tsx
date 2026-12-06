import { AppViewSwitch } from "@/components/app/AppViewSwitch";
import { RenterHome } from "@/components/app/discovery/RenterHome";
import { UserDashboardHome } from "@/components/user/UserDashboardHome";

export default function AccountOverviewPage() {
  return <AppViewSwitch app={<RenterHome />} desktop={<UserDashboardHome />} />;
}
