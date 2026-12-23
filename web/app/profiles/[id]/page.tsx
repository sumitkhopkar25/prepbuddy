import { auth0 } from "../../../lib/auth";
import { Navigation, SignIn } from "../../navigation";
import { Review } from "../views";

export const dynamic = "force-dynamic";

export default async function Profile({ params }: { params: Promise<{ id: string }> }) {
  const signedIn = Boolean(await auth0().getSession());
  const { id } = await params;
  return <><Navigation signedIn={signedIn} />{signedIn ? <Review key={id} id={id} /> : <SignIn />}</>;
}
