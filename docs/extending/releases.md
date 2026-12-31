# Publish, release and update

How an entry of the community catalog gets its id, how you publish one under your login, how a
version is released or yanked, and how a person installs a version, updates, pins and rolls back.
This guide uses `https://github.com/EquitySI/vth-community` as an example of a community
repository; the catalog vth reads is the one of the repository it ships with. The contract is
[Spec 41](../../specs/41_EXTENSION_INTERFACES.md) sections 5, 8.2 and 15 to 17, the commands are
[`vth plugins`](../cli/14_plugins.md).

## 1. Ids

Your owner name is your GitHub login in lower case. `equitysi` is the official owner: only the
maintainers publish under it, and its entries show **Official**; every other owner's entries show
**Community**. `vth`, `js`, `api` and the other reserved names belong to nobody.

| Entry | Id | Folder in a shared repository | Python import path |
|---|---|---|---|
| A package (data source, execution algorithm, broker) | `kimnt93.ppo` | `execution/kimnt93/ppo/` | `vth.community_kimnt93.ppo` |
| A JS plugin | `kimnt93/yahoo-chart` | `page/kimnt93/yahoo-chart/` | none |
| A market profile, a dataset recipe | `kimnt93/<name>` | `profile/` or `dataset/kimnt93/<name>/` | none |

A package's distribution name is its id (`kimnt93.ppo`); a `-` in the slug is `_` in the import
path. A person reads an entry of EquitySI by its name alone (`yahoo-chart`) and yours as
`<you>/<name>`. In a command a name alone works when only one plugin has it; when two owners use it,
vth lists both ids and chooses none, so give your readers the full id
([the names of plugins](../cli/14_plugins.md#the-names-of-plugins)). Rename an entry with
`former_names`: `<you>/<former name>` then still leads to it. The seven
packages that predate owners keep their names (`vector-trading-exec` is `equitysi.exec`).

Every entry has one of seven kinds: `profile` (a market profile), `connector` (a broker), `dataset` (a data source
package or a dataset recipe), `execution`, `page` (a JS plugin), `harness` (a chat harness) and `execution-profile` (an execution profile). In a version 2 catalog every
version sits at `<kind>/<owner>/<name>/<version>/`, and the entry's listing (kind, title, summary,
tags, license, support URL, change log, optional cover and screenshots) is the front matter of its
`README.md`, whose body is the description in markdown. In a version 3 or 4 catalog a version is a commit
and needs no folder ([section 3](#3-release-a-version)); a chat harness and an execution profile need a version 4 catalog. vth reads all four catalog versions, so
older folders (`plugins/`, `profiles/`, `datasets/`, `execution/<owner>.<name>`) keep working. After an upgrade, `vth plugins migrate` moves the install records and
the pins of this machine to the kinds of today ([`vth plugins`](../cli/14_plugins.md) section 11).

## 2. Publish under your login

Fork the repository, start the entry from its template and check it, as each first-entry guide
shows: [data source](data-source.md), [execution algorithm](execution-algo.md),
[broker](broker.md), [JS plugin](js-plugin.md). A [chat harness](harness.md) and an [execution profile](execution-profile.md) have no template yet.

```bash
make new TYPE=plugin OWNER=<you> SLUG=acme-view
make check TYPE=plugin ENTRY=plugins/<you>/acme-view
make build TYPE=plugin ENTRY=plugins/<you>/acme-view
```

`make check` runs the core's checker, the entry's own tests and, for a plugin, every version in an
offline mock host; `make build` builds the entry as `vth plugins install` will. A pull request
touches only folders of its author's login and never `index.json`.

## 3. Release a version

**A version is a release: one commit with a tag**, for every kind. The code stays in one place, `src/`,
and its manifest states the version. No folder is named after a version, and no released file is copied.

| Entry | Code | Manifest that states the version |
|---|---|---|
| A page | `src/` | `src/vth-plugin.json` |
| A market profile | `src/` | `src/profile.yaml`: `schema: vth.profile.v2`, `version`, `profile` |
| An execution profile | `src/` | `src/execution-profile.yaml`: `vt.exec.profile.v1`, with every field |
| A dataset recipe | `src/` | `src/dataset.json`: `vth.dataset.v2`, `version`, `requests`, `hosts`, `sends` |
| A package | `src/` | `pyproject.toml`, beside `src/`: `[project].version` |

1. Change the code in `src/`, raise the version in the manifest, and add a `## <version>` section to
   `CHANGELOG.md`.
2. Merge it. The release is the commit on `main` that carries the new version.
3. Tag that commit, and never move the tag: vth refuses an update from a release that was moved.

| Where the plugin is | Its tag | To yank it |
|---|---|---|
| in your own repository, at the root | `v<version>` | `yanked/v<version>` |
| in a folder of a shared one | `<kind>/<owner>/<name>/v<version>`, such as `page/equitysi/demo/v1.0.1` | `yanked/<kind>/<owner>/<name>/v<version>` |

```bash
git tag v1.0.1 && git push origin v1.0.1
```

The commit must be on a branch or a tag of the repository. Anyone can then install the plugin from
your repository, before it is in a catalog or without one (section 6).

`make check` refuses a changed release before it is merged:

| Rule | It refuses |
|---|---|
| `ENT-VERSION-FOLDER` | a folder named like a version, such as `1.0.1/`: the code is in `src/` |
| `ENT-RELEASED` | other files under a version that is released already: a fix is a new version |
| `PY-ONLY` | compiled code: a plugin is Python, or HTML and JS for a page |

A `src/profile.yaml` or `src/dataset.json` of the former schema is refused, because it states no version.
A release made before this keeps its folder `<version>/` and still installs from the commit that had it,
also after the folder is gone from `main`.

## 4. The catalog: `index.json`

`index.json`, at the root of the repository, lists every entry and every released version (a
package's commit, a copy kind's folder), `latest`, `yanked`, a `revision` and `generated_at`.
**Only the catalog workflow writes it**: on every push to `main` it runs
`scripts/build_catalog.py`, which adds a line for each new version, recomputes `latest`, raises
`revision` by one and checks the result with the core's catalog parser. vth reads that one file
over https and keeps it for ten minutes, so a new version shows within ten minutes of the merge.

In a version 3 catalog every version has its release's `commit`, and a `folder` only when the release
has a version folder. A line may also name the plugin's own `repository` and its `former_names`. A
vth that does not know a catalog version refuses it and says that it needs a newer vth. The rules are
in [Spec 41](../../specs/41_EXTENSION_INTERFACES.md) section 15.7.

## 5. Yank a bad version

Never delete or edit its line. Open a pull request that sets `"yanked": true` on it and, if it was
`latest`, sets `latest` to the highest version that is not yanked. A yanked version installs only
when a person names it with `--version` and `--allow-yanked`.

For an install from an address the tag says it: push `yanked/v<version>` (section 3) and leave the
release's own tag where it is. Who has that version installed is told by their next `update`.

## 6. Install, update, pin and roll back

Changes are typed in a terminal (Linux or macOS). A package needs a restart of `vth serve`, the
desktop app and running jobs; a JS plugin does not.

A package:

```text
vth plugins install kimnt93.ppo --version 1.0.0
vth plugins list
vth plugins update kimnt93.ppo
vth plugins pin kimnt93.ppo
vth plugins install kimnt93.ppo --version 1.0.0
vth plugins unpin kimnt93.ppo
```

`install` takes the latest version unless `--version` names one; `list` shows each package's
`latest`, `update_available`, `pinned` and `yanked`. `update` moves to the latest version; a pinned
package moves only to a version named with `--version`. Installing an older version with
`--version` is the rollback.

Every package is built from its source at the catalog's commit: a plugin is Python, or HTML and JS
for a page, and the checker's `PY-ONLY` rule refuses compiled code (a native library, a wheel, the
source or build file of a compiled language). A package an older vth installed from a prebuilt
wheel shows its source as `other`: run `vth plugins install <id> --version <version>` once to
build it from its source.

A plugin of any kind, from its own repository or a folder on your disk
([`vth plugins`](../cli/14_plugins.md) section 2):

```bash
vth plugins install --url <address>
vth plugins update kimnt93/acme-view
vth plugins update kimnt93/acme-view --version 1.0.0
vth plugins install kimnt93/acme-view --path ~/src/acme-view
```

`<address>` is the https address of the repository, and its owner's login is the owner of the plugin.
`install` takes the highest release, a tag `v<version>`; `update` moves to a higher one, and with
`--version` to the one you name, which may be older: the rollback. The folder of the last command is one
to try your own plugin from before you release it.

A JS plugin keeps every version it installed, one of them current:

```text
vth plugins install kimnt93/acme-view --version 1.0.0
vth plugins js-versions kimnt93/acme-view
vth plugins install kimnt93/acme-view
vth plugins pin kimnt93/acme-view
vth plugins js-use kimnt93/acme-view 1.0.0
vth plugins js-prune kimnt93/acme-view
```

`js-versions` lists the catalog's versions of the plugin and which are installed. `install`
without `--version` takes the latest and makes it current; like every install it prints the
manifest (`permissions`, `connect`, `sends`) before it copies anything. `pin` keeps the current
version through `js-update --all` and the update check. `js-use` switches back to a version that
is installed: the rollback. `js-prune` deletes the installed versions but the current one and the
one before it.

## 7. Addresses

A JS plugin opens at `/plugins/<owner>/<name>`, its files are served from
`/plugins-static/<owner>/<name>/<version>/` and its reads from
`/api/v1/plugins-js/<owner>/<name>/`. The old page address `/plugins/js/<name>` replaces itself
with the new one and keeps its query, so a bookmark still works. A plugin installed before owners
existed is read as `equitysi/<name>` and moved under `equitysi/` by its next change.

## 8. Changes by click

The server of `vth serve` also takes these changes from the page on its own machine, through a
two-step API: `prepare` shows the plan (the version, the full commit, the repository, the manifest
and what an update adds) and `apply` runs exactly that plan as long as the catalog still holds the
reviewed line, with the same checks and the same lock
as the terminal. The routes, the guard and every refusal are in
[Plugin changes by click](../api/plugins-changes.md).

* **A JS plugin** installs, updates, rolls back (`use`), pins and is removed from the local page.
* **A package, a market profile or a dataset** changes only from a **paired page**: the page asks
  for a code, `vth serve` writes it to the terminal it runs in, you type it into the page, and the
  page may change these items for 15 minutes. A server that cannot show a code (started in the
  background, by the desktop app or on Windows) offers no pairing: use the terminal, as in section 6.
* A bot, a scheduler worker, a harness turn, a phone, a tablet and another computer are refused.

The buttons of the Plugins page that call this API are not built yet: until they are, the page
shows the command to copy into a terminal.
