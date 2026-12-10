import { useReducer, useState } from "react";
import type { ProfileRow, ProfilesApi, ProfilesContent } from "../../design/contract/profiles";
import { toErrorView, useResource } from "../shared/resource";
import { canValidate, initialLocal, pathOf, profilesReducer, type ProfilesAddress } from "./model";
import { ProfilesView } from "./ProfilesView";

// S-16 as a container: loads the profiles and runs the validator. What the person chose is the address the route gives; every change goes back through it. All the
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
}

export function Profiles({ api, now, address, onAddress, onSearchTyped, onBacktest }: ProfilesProps) {
  const resource = useResource<ProfilesContent>((signal) => api.list(signal), { now, isEmpty: (content) => content.items.length === 0 });
  const [local, dispatch] = useReducer(profilesReducer, undefined, initialLocal);
  // The search follows what is typed; a new address (Back, a link) puts its own text in the field.
  const [search, setSearch] = useState({ from: address.q, text: address.q });
  if (search.from !== address.q) {
    setSearch({ from: address.q, text: address.q });
  }

  const validate = (path: string) => {
    const sent = path.trim();
    dispatch({ type: "validating" });
    api.validate(sent).then(
      (result) => dispatch({ type: "validated", result }),
      (error: unknown) => dispatch({ type: "validateFailed", path: sent, message: toErrorView(error).message }),
    );
  };

  /** A custom profile's own file is put in the field and checked at once; a built-in one has none to check. */
  const checkFile = (row: ProfileRow) => {
    if (row.builtin) {
      dispatch({ type: "openValidator" });
      return;
    }
    const path = pathOf(row);
    dispatch({ type: "checkFile", path });
    validate(path);
  };

  return (
    <ProfilesView
      state={resource.state}
      address={address}
      search={search.text}
      shown={local.shown}
      validatorOpen={local.validatorOpen}
      validator={local.validator}
      onAddress={(next) => {
        if (next.kind !== address.kind || next.sort !== address.sort || next.asc !== address.asc) {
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
      onBacktest={onBacktest}
      onCheckFile={checkFile}
      onCloseValidator={() => dispatch({ type: "closeValidator" })}
      onPath={(text) => dispatch({ type: "path", text })}
      onValidate={() => (canValidate(local.validator) ? validate(local.validator.path) : dispatch({ type: "attempt" }))}
      onRetry={resource.retry}
    />
  );
}
