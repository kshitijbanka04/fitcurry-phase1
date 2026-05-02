import Magazine from "@/components/Magazine";

export default function AnchorFeed({
  params,
}: { params: { id: string } }) {
  return <Magazine anchorId={params.id} />;
}
