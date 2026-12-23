import { useReducer, useState } from "react";
import type { ProfilesApi, ProfilesContent } from "../../design/contract/profiles";
import { PluginInstalls, type PluginInstallApi } from "../shared/PluginInstalls";
import { toErrorView, useResource } from "../shared/resource";
import { canValidate, initialLocal, profilesReducer, type ProfilesAddress } from "./model";
import { ProfilesView } from "./ProfilesView";

// S-16 as a container: loads the profiles and runs the validator (the YAML text goes to `profiles validate -`). What the person chose is the address the route gives; every change goes back through it. All the
// looks are in ProfilesView.

export interface ProfilesProps {
  api: ProfilesApi;
  /** The time of the data, from the clock the app uses. */
  now: () => string;
  address: ProfilesAddress;
  /** Open another address: a profile, a pick, a filter, a sort. */
  onAddress: (address: ProfilesAddress) => void;
  /** Keep the typed search in the address without a history entry per letter. */
  onSearchTyped: (address: ProfilesAddress) => void;
  /** Start a backtest with this profile. */
  onBacktest: (id: string) => void;
  /** Open the plugin a community profile came from (`owner/name`). */
  onPlugin?: ((plugin: string) => void) | undefined;
  /** The profile plugins of the catalog, installed in place under the list (UX11-19). */
  installs?: PluginInstallApi | undefined;
}

export function Profiles({ api, now, address, onAddress, onSearchTyped, onBacktest, onPlugin, installs }: ProfilesProps) {
  const resource = useResource<ProfilesContent>((signal) => api.list(signal), { now, isEmpty: (content) => content.items.length === 0 });
  const [local, dispatch] = useReducer(profilesReducer, undefined, initialLocal);
  // The search follows what is typed; a new address (Back, a link) puts its own text in the field.
  const [search, setSearch] = useState({ from: address.q, text: address.q });
  if (search.from !== address.q) {
    setSearch({ from: address.q, text: address.q });
  }

  const validate = (text: string) => {
    dispatch({ type: "validating" });
    api.validate(text).then(
      (result) => dispatch({ type: "validated", text, result }),
      (error: unknown) => dispatch({ type: "validateFailed", text, message: toErrorView(error).message }),
    );
  };

  return (
    <ProfilesView
      state={resource.state}
      address={address}
      search={search.text}
      shown={local.shown}
      page={local.page}
      size={local.size}
      validatorOpen={local.validatorOpen}
      validator={local.validator}
      onAddress={(next) => {
        if (next.kind !== address.kind || next.source !== address.source || next.sort !== address.sort || next.asc !== address.asc) {
          dispatch({ type: "firstPage" });
        }
        setSearch({ from: next.q, text: next.q });
        onAddress(next);
      }}
      onSearch={(text) => {
        dispatch({ type: "firstPage" });
        // `from` stays: the address that arrived is still the old one until something navigates.
        setSearch({ from: address.q, text });
        onSearchTyped({ ...address, q: text });
      }}
      onMore={() => dispatch({ type: "more" })}
      onPage={(page) => dispatch({ type: "page", page })}
      onPageSize={(size) => dispatch({ type: "pageSize", size })}
      onBacktest={onBacktest}
      onPlugin={onPlugin}
      onCheck={() => dispatch({ type: "openValidator" })}
      onCloseValidator={() => dispatch({ type: "closeValidator" })}
      onText={(text) => dispatch({ type: "text", text })}
      onValidate={() => (canValidate(local.validator) ? validate(local.validator.text) : dispatch({ type: "attempt" }))}
      onRetry={resource.retry}
      plugins={
        installs ? (
          <PluginInstalls
            api={installs}
            kind="profile"
            now={now}
            title="Profile plugins"
            subtitle="A profile plugin adds a profile to the list above, ready for a backtest."
            doneNote={(item) => `${item.adds ?? item.title} is listed with the profiles.`}
            onInstalled={resource.refresh}
          />
        ) : undefined
      }
    />
  );
}
