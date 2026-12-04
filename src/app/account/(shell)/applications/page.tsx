import { AppViewSwitch } from "@/components/app/AppViewSwitch";
import { ApplicationsScreen } from "@/components/app/journey/ApplicationsScreen";
import { FullPage } from "@/components/app/journey/shared";
import { ApplicationsManager } from "@/components/user/ApplicationsManager";

export default async function ApplicationsPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const { full } = await searchParams;
  return (
    <AppViewSwitch
      app={
        full ? (
          <FullPage title="Applications" back="/account/applications">
            <ApplicationsManager />
          </FullPage>
        ) : (
          <ApplicationsScreen />
        )
      }
      desktop={<ApplicationsManager />}
    />
  );
}
