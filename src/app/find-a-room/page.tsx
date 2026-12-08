import { Suspense } from "react";
import { UserSessionProvider } from "@/components/user/UserSessionContext";
import { RentBrowser } from "@/components/user/RentBrowser";
import { Loader } from "@/components/ui/Loader";
import { AppViewSwitch } from "@/components/app/AppViewSwitch";
import { SearchResults } from "@/components/app/discovery/SearchResults";

export default function PublicFindARoomPage() {
  return (
    <Suspense fallback={<Loader label="Loading available rooms" />}>
      <AppViewSwitch
        app={<SearchResults variant="public" />}
        desktop={
          <div className="min-h-screen bg-[#EDF1F8] p-4 dark:bg-slate-950 sm:p-6 lg:p-8">
            <div className="mx-auto max-w-[1560px]">
              <UserSessionProvider user={null}>
                <RentBrowser />
              </UserSessionProvider>
            </div>
          </div>
        }
      />
    </Suspense>
  );
}
