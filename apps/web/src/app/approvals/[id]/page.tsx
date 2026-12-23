import { LetterPage } from "@/components/letter/letter-page";

export const dynamic = "force-dynamic";

export const metadata = { title: "Letter" };

export default async function Page(props: PageProps<"/approvals/[id]">) {
  const { id } = await props.params;
  return <LetterPage id={id} from="approvals" />;
}
