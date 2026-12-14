import { Suspense } from "react";
import { AppViewSwitch } from "@/components/app/AppViewSwitch";
import { SearchResults } from "@/components/app/discovery/SearchResults";
import { RentBrowser } from "@/components/user/RentBrowser";

export default function RentPage() {
  return (
    <Suspense>
      <AppViewSwitch app={<SearchResults />} desktop={<RentBrowser />} />
    </Suspense>
  );
}
