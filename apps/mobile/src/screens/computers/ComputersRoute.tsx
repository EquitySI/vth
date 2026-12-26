import { useLocalSearchParams, useRouter } from "expo-router";
import { ComputersScreen } from "./ComputersScreen";

/** `/computers`, `/computers/<id>` and the pair sheet over them (`?pair=1`). */
export function ComputersRoute() {
  const router = useRouter();
  const { id, pair, link } = useLocalSearchParams<{ id?: string; pair?: string; link?: string }>();
  return (
    <ComputersScreen
      id={id}
      pairing={pair === "1"}
      link={link}
      navigate={(address, how) => (how?.replace ? router.replace(address as never) : router.navigate(address as never))}
    />
  );
}
