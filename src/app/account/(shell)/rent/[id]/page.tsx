import { AppViewSwitch } from "@/components/app/AppViewSwitch";
import { RoomDetails } from "@/components/app/discovery/RoomDetails";
import { ListingDetailView } from "@/components/user/ListingDetailView";

export default async function ListingDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <AppViewSwitch app={<RoomDetails listingId={id} />} desktop={<ListingDetailView listingId={id} />} />;
}
