import { auth0 } from "../../lib/auth";
import { Navigation, SignIn } from "../navigation";
import { History } from "./views";

export const dynamic = "force-dynamic";

export default async function Profiles() {
  const signedIn = Boolean(await auth0().getSession());
  return <><Navigation signedIn={signedIn} />{signedIn ? <History /> : <SignIn />}</>;
}
