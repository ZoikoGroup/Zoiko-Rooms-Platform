import { AppViewSwitch } from "@/components/app/AppViewSwitch";
import { RentalsScreen } from "@/components/app/journey/RentalsScreen";
import { FullPage } from "@/components/app/journey/shared";
import { RentalsManager } from "@/components/user/RentalsManager";

export default async function RentalsPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const { full } = await searchParams;
  return (
    <AppViewSwitch
      app={
        full ? (
          <FullPage title="Rentals" back="/account/rentals">
            <RentalsManager />
          </FullPage>
        ) : (
          <RentalsScreen />
        )
      }
      desktop={<RentalsManager />}
    />
  );
}
