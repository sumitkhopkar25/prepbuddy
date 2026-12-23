import { auth0 } from "../lib/auth";
import { cvUploadLimit } from "../lib/upload-limits";
import { Navigation, SignIn } from "./navigation";
import { Onboarding } from "./onboarding";

export const dynamic = "force-dynamic";

export default async function Index() {
  const signedIn = Boolean(await auth0().getSession());
  return <><Navigation signedIn={signedIn} />{signedIn ? <Onboarding fileLimit={cvUploadLimit()} /> : <SignIn />}</>;
}
