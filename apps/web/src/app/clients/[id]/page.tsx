import { ClientPage } from "@/components/client/client-page";

export const dynamic = "force-dynamic";

export const metadata = { title: "Client" };

export default async function Page(props: PageProps<"/clients/[id]">) {
  const { id } = await props.params;
  return <ClientPage id={id} from="clients" />;
}
