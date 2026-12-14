import { AppViewSwitch } from "@/components/app/AppViewSwitch";
import { SubletsScreen } from "@/components/app/journey/SubletsScreen";
import { FullPage } from "@/components/app/journey/shared";
import { SharedRoomsPanel } from "@/components/user/SharedRoomsPanel";
import { SubletRequestsList } from "@/components/user/SubletRequestsList";

export default async function SubletsPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const { full, id, sent } = await searchParams;
  const selectedId = typeof id === "string" && /^\d+$/.test(id) ? Number(id) : undefined;
  const desktop = (
    <>
      <SharedRoomsPanel mode="renter" />
      <SubletRequestsList />
    </>
  );
  return (
    <AppViewSwitch
      app={
        full ? (
          <FullPage title="Sublets" back="/account/sublets">
            {desktop}
          </FullPage>
        ) : (
          <SubletsScreen selectedId={selectedId} justSent={sent === "1"} />
        )
      }
      desktop={desktop}
    />
  );
}
