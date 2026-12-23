import { useNavigate } from "react-router-dom";
import { profilesApi } from "../api/profiles";
import { useAddressState } from "../components/workspace/useAddressState";
import { UpdatingMark } from "../design/primitives";
import { Profiles as ProfilesScreen } from "../screens/profiles/Profiles";
import { ADDRESS_DEFAULTS, addressOf, queryOf, type ProfilesAddress } from "../screens/profiles/model";
import { pluginAddress } from "../screens/datasets/entries";
import { pluginInstallApi } from "../screens/shared/PluginInstalls";

const now = () => new Date().toISOString();

/** Profiles (S-16, Spec 16 section 18.16, `/research/profiles`): the built-in and custom market profiles as one table with the
 * rules of the open one beside it, and the validator. What a person chose (the open profile, the picked ones, the
 * search, the kind and the sort) is in the address (section 13.2). */
export function Profiles() {
  const navigate = useNavigate();
  const [state, set] = useAddressState(ADDRESS_DEFAULTS);
  const address = addressOf(state);
  return (
    <>
      {/* The shell does not mount the mark yet; a read again that keeps the data says "Updating" here. */}
      <UpdatingMark />
      <ProfilesScreen
        api={profilesApi}
        now={now}
        address={address}
        onAddress={(next: ProfilesAddress) => set(queryOf(next))}
        onSearchTyped={(next: ProfilesAddress) => set(queryOf(next), { replace: true })}
        onBacktest={(id) => navigate(`/research/runs/book?profile=${encodeURIComponent(id)}`)}
        onPlugin={(plugin) => navigate(pluginAddress(plugin))}
        installs={pluginInstallApi}
      />
    </>
  );
}
