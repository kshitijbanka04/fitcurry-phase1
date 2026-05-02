import OutfitDetailClient from "@/components/OutfitDetail";

export default function OutfitDetailPage({
  params,
}: { params: { id: string } }) {
  return <OutfitDetailClient outfitId={params.id} />;
}
