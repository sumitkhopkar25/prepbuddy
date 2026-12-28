import { auth0 } from "../../lib/auth";
import { Navigation, SignIn } from "../navigation";
import { TargetDirection } from "./target-direction";

export const dynamic = "force-dynamic";

export default async function TargetPage() {
  const signedIn = Boolean(await auth0().getSession());
  return <>
    <Navigation signedIn={signedIn} />
    {signedIn ? <TargetDirection /> : <SignIn />}
  </>;
}
