# 14. `vth plugins`: plugin packages and JS plugins

**Install only from a repository you trust.** A Python package is code that runs with your rights:
installing it builds it, checking it imports it, and every later start of vth loads it. A
connector package also receives the credentials of the account it trades. The manifest that
`vth plugins install` shows before pip runs (`hosts`, `sends`, `credentials`) is a declaration for
you to review, not a wall: vth stops honest mistakes, not a package that opens a socket itself.
There is no signing yet. A JS plugin is not trusted code either, but it runs in a browser sandbox
and never on this machine (section 8).

`vth plugins` lists, installs, updates and removes Python plugin packages (a data source, an
execution algorithm, a broker connector or a chat harness) and installs JS plugins
([Spec 37](../../specs/37_PLUGIN_PACKAGES.md), [Spec 41](../../specs/41_EXTENSION_INTERFACES.md)).
Schemas: [07 §4.49 and §4.50](07_json_schemas.md).

| Package | Kind | What it adds |
|---|---|---|
| `vector-trading-connectors` | `connector` | The LIVE halves of the venue connectors (entry point group `vector_trading.connectors`). Live runs place orders through them. |
| `vector-trading-exec` | `execution` | External execution algorithms (entry point group `vector_trading.execution`). Exec runs choose child orders with them. |
| any other name | `dataset`, `execution`, `connector` or `harness` | A package from the catalog, an address or a local folder (section 2): a data source (group `vector_trading.sources`), an execution algorithm, a broker connector or a chat harness (group `vector_trading.harnesses`). |

A plugin has one of seven kinds: `profile` (a market profile), `connector` (a broker),
`dataset` (a data source package or a dataset recipe), `execution` (an algorithm), `page` (a
JS plugin), `harness` (a chat harness, the program of a coding agent in `vth chat`) and
`execution-profile` (an execution profile, one file that says how an order is worked:
[16_exec_profiles.md](16_exec_profiles.md)). The former names still work where you type a kind: `js` and `plugin` mean `page`,
`source` and `data` mean `dataset`, `broker` and `connectors` mean `connector`. Connector ids,
source ids, algorithm names and package names did not change. A plugin is Python, or HTML and JS
for a page: vth installs no compiled code.

A plugin comes from the catalog, by its id (section 10), or from a source you type: an `https://` git
address or a local folder (section 2). A package other than the two above needs a valid `[tool.vth]`
manifest in its `pyproject.toml`.

### The names of plugins

A plugin of EquitySI is shown by its name and is **official**: `period-stats`. Any other is shown as
`<user>/<repository>` and is **community**: `kimnt93/trading-stats`. Official means that the files
came from EquitySI, from the catalog or its own GitHub address: a plugin with an `equitysi` id that
you installed from a folder or from another address shows its full id and `community`.

Where a command below takes a plugin, you can type:

* its full id, `<owner>/<name>` or `<owner>.<name>`, or the exact name of its package;
* its name alone, when it means one plugin. When two plugins have it, vth changes nothing and lists
  both full ids:

  ```text
  demo is the name of 2 plugins. Give the full id:
    equitysi/demo  page  official   vth plugins install equitysi/demo
    kimnt93/demo   page  community  vth plugins install kimnt93/demo
  ```

* a former name, as `<owner>/<former name>`; vth says what it is called now. A former name alone
  installs nothing: vth answers with the command that has the full id. A name that a plugin of the
  catalog has today never means the plugin that had it before.

For `update`, `remove`, `pin`, `unpin`, `js-use` and `js-prune` the name is looked up among what is
installed, for the others in the catalog. `js-install` with `--url` or `--path` takes the full id.
An address with a former name of a repository of the catalog is read at the present one, and vth
prints both. When an installed plugin has a new id, `update` changes nothing and prints the two
commands that replace it: `vth plugins remove <old id>`, then `vth plugins install <new id>`.

## 1. `vth plugins list`

```text
vth plugins list [--json]
```

It runs everywhere: a terminal, the gateway, the desktop app and the web page. For each package it
shows whether it is installed, its version and source, whether it loads into this core (`ok`,
`broken` with the error, or `not_installed`) and what it provides: the `<id>:<ENVIRONMENT>` keys of
its connectors, the names of its algorithms, the ids of its data sources, or the name of its harness. The two packages of the
table above come first, each only while it is installed or a source holds it, so that every row that
says `not_installed` can be installed. Then comes every other installed distribution that registers an entry point in
`vector_trading.connectors`, `vector_trading.execution`, `vector_trading.sources` or
`vector_trading.harnesses`, sorted by name
(one item per distribution and group). A `git` source also shows its `folder`, or null when the
package was built from the repository root. A package installed from a prebuilt wheel by an
older vth shows as `other`; `vth plugins install <id> --version <version>` builds it again from its
source. An item's `kind` is `connector`, `execution`, `dataset`, `profile`, `harness` or `execution-profile`
(section 11). The table
starts with Name, Id, Kind and Tier; with `--json` the name a person reads is `display_name`.

Pages are not in the table. When some are installed, the text ends with a line that counts them and
names the command that lists them (section 8), such as `3 pages are installed: vth plugins js-list`.
The JSON has no such line.

A plugin installed from an address or a folder shows that source: `git` with its address, commit and
folder, or `folder` with its path. `update_available` and `yanked` compare with the catalog only.
**`list` cannot say that a version installed from an address was yanked since**, because it asks no
address; `vth plugins update <name>` asks, and says it.

`list` sends nothing itself. When a package is installed, it starts one new Python process that
loads the installed packages, so their code runs. It never imports plugin code in its own process.

Status is `included` for a plugin that came with the desktop app or the Docker image (`included` is
true in the JSON). `starter` in the JSON names the plugins of the starter groups (section 12); a row of the
group `chat` also says with `program_found` whether the program of that harness is on this computer.

`changes` says how plugins are changed on this machine: `terminal` (Linux and macOS), `by_hand`
(Windows, section 6) or `none` (the desktop app's bundled build, which has the packages it came
with and installs no other). `cli` is the `vth` of this Python environment; start a copied command with it.

## 2. Install

```text
vth plugins install [<name>] --url https://<host>/<owner>/<repo> [--version <version> | --commit <40-hex commit>] [--folder <folder>] [--allow-yanked] [--dry-run]
vth plugins install [<name>] --path <folder> [--dry-run]
```

One command installs a plugin of **any of the seven kinds** from a repository or from a folder on your
disk. `vth plugins install <id>` without either takes it from the catalog (section 10).

```text
vth plugins install --url https://github.com/<you>/<plugin> --dry-run
vth plugins install --url https://github.com/<you>/<plugin>
vth plugins install --url https://github.com/<you>/<plugin> --version 1.0.0
vth plugins install <you>/<plugin> --path ~/src/<plugin>
```

**Which version.** A release is a git tag `v<version>`, such as `v1.0.0`.

* Without `--version`, vth takes the highest release that is neither a prerelease nor yanked. A
  release is yanked when its author adds the tag `yanked/v<version>`; it then installs only with
  `--version` and `--allow-yanked`.
* An address without a release installs its newest commit, and vth says so: such an install cannot be
  rolled back by version. `--commit` takes one exact commit, which must be on a branch or a tag.
* The version in the plugin's manifest must be the one of the tag; otherwise nothing is installed.

**Where the plugin is.** vth finds it, and its kind, by its manifest: `src/vth-plugin.json` (a page),
`src/profile.yaml` (a market profile), `src/execution-profile.yaml` (an execution profile),
`src/dataset.json` (a dataset recipe) or `pyproject.toml` (a package). They are at the root of the repository, or in the folder `--folder` names (1 to 4 parts). A
release that keeps its files in a folder `<version>/`, as older ones do, installs too. A place with two
plugins, or with none, is refused.

**Its name.** From `https://github.com/<login>/<repo>` you may leave the name out: the owner is the
login, and the name is the one in the manifest, else that of the repository. From any other host, give
the full id `<owner>/<name>`, or the exact name of a package. A name of `equitysi` is accepted only from
EquitySI's own address.

`--url` must look like `https://<host>/<owner>/<repo>`: no user, password, query, fragment or spaces.
vth always installs a full commit hash, never a branch or a tag. Do not edit a `--path` folder while the
install runs; a symbolic link in it is refused.

**Before anything is installed** vth prints the kind, the id, the version, the commit, the hosts the
plugin reaches, what it sends and the credentials it asks for. `--dry-run` prints that and installs
nothing. Read it first: **a connector, an algorithm or a chat harness from an address is code that runs
with your rights.** A package is then built into a temporary stage, checked there in a new Python process, and only
then installed and checked again. A stage that does not load ends with `status: check_failed`, exit
code 1, and leaves the environment as it was. A profile of either kind, a recipe and a page run no code on this machine.

**A chat harness** starts a program of yours, so vth says that too: which program is started with your
rights, which of its settings are read, and which variables are set for it.

```text
starts: the program claude on this PC, with your rights: it can do there what you can do
reads: ~/.claude/settings.json, only the fields model
```

A harness may have a second `reads:` line: the file where its program keeps its own list of models. vth reads it only
when the program itself gives no list.

What that program sends, and to whom, stands under `sends`. The plugin does not install the program and signs
in nowhere: you do both yourself.

### 2.1 A repository of many plugins: `--folder`

```text
vth plugins install --url https://github.com/<login>/<community> --folder page/<owner>/<name>
vth plugins install vth-data-example --url https://<host>/<owner>/<community> --folder data/example --dry-run
```

* In a repository of many owners the folder `<kind>/<owner>/<name>` says whose plugin it is, so
  `page/kimnt93/x` is `kimnt93/x` whatever the address. Another name for it is refused. The older
  folders `data/<name>`, `execution/<name>` and `broker/<name>` of a package work too.
* The releases of such a plugin are the tags `<folder>/v<version>`, a yanked one
  `yanked/<folder>/v<version>`.
* A package's `pyproject.toml` must hold a `[tool.vth]` manifest:

  ```toml
  [tool.vth]
  kind = "dataset"                     # "dataset" | "execution" | "connector" | "harness"
  contract_revision = 1
  hosts = ["api.example.com"]          # the hosts it contacts
  sends = "The symbol list, to api.example.com."
  credentials = ["API_KEY"]            # the fields it asks for
  ```

  The kind must be the one the folder holds (`data` holds `dataset`, `execution` holds
  `execution`, `broker` holds `connector`, `harness/<owner>/<name>` holds `harness`). The former
  `kind = "source"` is read as `dataset`. A harness also has the table `[tool.vth.harness]`
  ([Your chat harness as a plugin](../extending/harness.md#3-the-manifest)).
  `native` and `languages` are refused: a package is Python only and builds with setuptools.
* The whole commit is checked, with or without a folder: a `.gitmodules` or a submodule anywhere, and a
  `filter=lfs` in any `.gitattributes`, are refused; so is a symbolic link among the plugin's files.
  The build rule of section 5 applies to the package's `pyproject.toml`.
* The stage must hold exactly the one package that the entry points of the manifest's group name
  and its dist-info; anything else, such as a `vector_trading/` folder, is `check_failed`.
* The check imports the entry points of the package's group in a new process, offline, and runs the
  conformance function of its kind (`check_source`, `check_algo`, `check_connector`, `check_harness`). A finding
  is the `error` of the item. A data source whose id a built-in source already serves is refused;
  the official plugin of such a source is the exception.

## 3. Update, roll back and remove

```text
vth plugins update <name> [--version <version> [--allow-yanked] | --commit <40-hex commit>] [--accept-changes]
vth plugins remove <name> [--yes]
```

* `update` reads the source again that the plugin was installed from. From an address it takes the
  highest release above the installed one; with none it is `unchanged`. **`--version` names a release,
  also an older one: that is the rollback.** A plugin installed from a commit, or from an address that
  had no release then, moves to the highest release when that is higher. A folder is read again as it is
  now. A plugin from the catalog moves to its latest version (section 10).
* A pinned plugin (`vth plugins pin <name>`) moves only with `--version`.
* When the tag of the installed version names another commit now, vth stops: `v1.0.1 of <url> was moved;
  remove the plugin and install it again if you trust the change`. When the installed version was yanked,
  `update` says so.
* An editable install, an install by hand or from a package index, and a package that is not installed are
  refused.
* **A chat harness that asks for more than the installed version is refused until you say yes.** That is a new
  program, a new variable that it sets for its program, a new file or field that it reads, other words on what is
  sent, or a new host, permission or credential. vth names each of them and the command that takes them, changes
  nothing and ends with exit code 1; it never waits for an answer. `install` over an installed harness is
  refused in the same way. When the manifest of the installed version cannot be read, vth cannot say what is
  new: it lists all that the new version asks for, and wants the same yes. A first install, and a version that asks for the same
  or less, go on without it.

  ```text
  error: <you>/<name> 1.1.0 asks for more than the installed 1.0.0. Nothing was changed. To take it, run: vth plugins update <you>/<name> --version 1.1.0 --accept-changes. New:
    - starts the program, with your rights: other-agent
    - reads: ~/.demo-agent/settings.json: effort
  ```
* **An execution profile keeps its versions side by side.** `update` and `install --version` store one more and replace
  none, and no account and no strategy changes to it. The same version with other content is refused. The list and the page show the version it is pinned at, else the highest one;
  `vth exec profiles list` shows them all. `remove` removes every version;
  `vth exec profiles remove <id>@<version>` removes one ([16_exec_profiles.md](16_exec_profiles.md)).
* `remove` runs `pip uninstall` for a package and checks that a new Python process no longer finds it.
* Before anything is removed, `remove` names what uses the plugin and asks once: the accounts of a
  connector, the market profiles that extend a profile, the datasets that came from a data source, the
  followed datasets, and the alphas, saved strategies, bot commands and schedules that name it. Of a chat
  harness these are the bots, the schedules and the chats that use it, and the chat default. They are
  kept, and a later turn of theirs says which plugin to install: no other harness answers in its place. Of an
  execution profile these are the accounts and strategies that use it: their next order is refused until you install it
  again or choose another. Nothing can choose one yet, so today the list is empty.

  ```text
  These use equitysi/simple-spot and stop working without it:
    market profiles that extend it: tight
    schedules: analyst/daily
  Remove equitysi/simple-spot? [y/N]:
  ```

  A file or a store that vth cannot read is listed under `could not be checked`. A plugin that nothing
  uses is removed without a question. `--yes` shows the list and goes on. Without a terminal and without
  `--yes` nothing is changed (exit code 1). The Plugins page shows the same list in its review. The
  package is not imported for it, so one that no longer loads can be removed too.
* Removing a plugin that is not installed is `status: unchanged`, exit code 0, when the name is a full id.
  Any other text that nothing installed has is an error.
* After a no or a Ctrl-C the command says `Cancelled. Nothing was changed.`, exit code 4. When the Ctrl-C
  came while pip was already changing the environment, it says so instead: run `vth plugins list`.

## 4. Who may change plugins, and restart

`install`, `update`, `remove`, `js-install` and `js-remove` run only when a person types them on
their own terminal (Linux or macOS). The gateway, the desktop app, bots, the phone and programs that
start vth are refused.

The one exception is the Plugins page of `vth serve` in local mode, opened on the server's own machine
([Plugin changes by click](../api/plugins-changes.md)). It has buttons for the same changes:

* **Install** (**Download** in the review of a dataset), **Update to**, **Roll back**, **Install again**,
  **Remove**, and **Pin** or **Unpin**. **Starter plugins** opens the plugins of a group one after the
  other (section 12).
* Each button but Pin and Unpin first opens a review: the version, the commit, where the files come
  from, the hosts, what the plugin sends, and for a removal what stops working. Only the button in the
  review changes something; **Cancel** and closing it change nothing.
* A page (a JS plugin) changes at once. For a package, a market profile or a dataset the page asks you to
  pair it first: `vth serve` writes a code to its own terminal, you type it into the page and press
  **Pair this page**. The page stays paired for 15 minutes.
* While a change runs, **Cancel the change** stops it, until the install itself has begun.
* When the server cannot show a code (it runs in the background, in the desktop app or on Windows), and
  on a page opened from another machine, the page shows the command to copy into a terminal instead.

The page runs the same commands under the same lock. Bots, scheduler workers, harness turns and other
machines are refused there too.

One change runs at a time per Python environment; a second one is refused until the first ends.

A change touches only the Python environment. `vth serve`, the desktop app and running paper, live
and exec runs keep the code they loaded. After `status: changed`:

```text
Restart vth serve, the desktop app and any paper, live or exec run to load the change.
```

## 5. Git sign-in and pip settings

vth runs your own `git` (2.43 or newer) and `pip` with your settings: your proxy, your git
credential helper, hooks and filters, and your pip index and configuration work as in any git or
pip command. git never prompts for a password here; sign in to the host with your credential
helper first.

pip builds exactly the commit vth read. vth gives pip the commit as `<commit>^0`, which no branch
or tag can be named, and git reads the attributes of pip's checkout (`.gitattributes`) from that
commit, not from the default branch pip checks out first. vth's own git calls read no repository
attributes. git variables that point at another repository (`GIT_DIR`, `GIT_WORK_TREE`,
`GIT_OBJECT_DIRECTORY` and the rest of `git rev-parse --local-env-vars`, and `GIT_NAMESPACE`) are
not passed on, and git does not download bundles a server offers (`transfer.bundleURI=false`).

When a host cannot be reached, vth says `no network connection to <host>`; only when the host answers
and git still cannot read the repository does the message point at the address and your sign-in.

vth refuses, and says why:

* **Redirects.** A URL that redirects, such as a renamed repository: type the URL it redirects to.
* **Rewritten URLs.** A URL that your `url.<base>.insteadOf` setting rewrites: vth fetches only the
  URL you type.
* **Submodules.** A repository with submodules (or a `.gitmodules` in any letter case): a
  submodule can fetch from other hosts.
* **Git LFS files.** A `filter=lfs` in any `.gitattributes` of the commit is refused before pip
  runs. A file that your own git attribute files mark `filter=lfs` is refused when pip checks it
  out, at the commit or on the default branch, which pip checks out first. Git LFS only on the
  default branch, with a `--commit` that has none, is not refused: pip reads that commit's
  attributes, git-lfs is never started and no Git LFS file is downloaded.
* **Other protocols.** git may use https only.
* **A commit the host does not serve.** vth's clone and pip's clone fetch the branches and tags,
  and git fetches a commit on none of them from the same host only when that host serves it.
* **Builds other than setuptools alone.** `pyproject.toml` must say
  `requires = ["setuptools>=77"]` (an upper bound may follow) and
  `build-backend = "setuptools.build_meta"`, with no `backend-path`, and the source has no
  `setup.py` or `setup.cfg`. Any other build can make pip fetch other packages or URLs.
* **A `pyproject.toml` pip could read differently.** It must be a plain file, not a link or a
  folder. No other top-level name may read as `pyproject.toml`, `setup.py`, `setup.cfg` or
  `.gitmodules` on a disk that ignores letter case (macOS by default), such as `SETUP.PY` or a
  second `PyProject.toml`. No git attribute may change it on checkout (`ident`,
  `working-tree-encoding` or a `filter`, from the commit's `.gitattributes` or your own
  attribute files). Line-end conversion (`eol`, `core.autocrlf`) is allowed: it cannot change
  what vth checks.

vth's own `VT_*` variables, which can hold connector credentials, are kept from git, pip, the build
and the check. Your other environment variables are not.

## 6. Windows, by hand

Changes are refused on Windows. Install with the Python of vth's environment, then check:

```text
python -m pip install --no-deps "vector-trading-exec @ git+https://<host>/<owner>/<repo>@<commit>^0"
vth plugins list
```

For a package in a folder, add `#subdirectory=<folder>` to the requirement, after `^0`.
`js-install` and `js-remove` are refused on Windows too, and there is no by-hand route for a JS
plugin; `vth plugins js-list` works.

## 7. Outbound data

What these commands send, as the owner allowed it:

> Outbound data (asked for by this issue): `vth plugins install` and `vth plugins update`, typed by a person on their own terminal, run that person's git and pip with the person's own settings, so their proxy, credentials and git programs (such as a credential helper, a hook, or a git filter other than Git LFS) work as in any git or pip command. (1) For an `--url` source, git contacts only the host of the `https://` URL the person typed: `git ls-remote`, a clone by vth that reads the commit's file list, `pyproject.toml` and all of the commit's `.gitattributes` files, and a clone by pip that checks out the default branch, then the commit, and builds it, with git's User-Agent and the person's git credentials for that host; vth makes git refuse redirects, submodules, Git LFS files, every protocol but https, and URLs that the person's git settings rewrite. (2) pip contacts the package indexes the person configured (by default `https://pypi.org/simple/`, with files from `https://files.pythonhosted.org`) and the file hosts they link to, only to download `setuptools`, the one build requirement vth accepts, with pip's standard User-Agent: the versions of pip, Python, the operating system (with its distribution, kernel and libc) and OpenSSL, of setuptools and the Rust compiler when installed, the CPU type, whether it looks like a CI run, and `PIP_USER_AGENT_USER_DATA` if the person set it; `--no-deps` stops runtime dependency downloads. (3) Building and checking the package run the package's own code, as every later load of it does, and vth does not limit what that code sends. `vth plugins remove` sends nothing; `vth plugins list` sends nothing itself and loads the installed packages, whose code (3) covers.

And for the plugins of any kind that you install from an address (section 2):

> For a repository address that a person typed, git also reads from that same host the names of the release tags and the plugin's own files at the chosen commit: the files of a page, `profile.yaml`, `dataset.json` or `pyproject.toml`. No other host is contacted, and nothing about the machine or the installed plugins is sent.

Of an execution profile the file is `execution-profile.yaml`, read in the same way from the same host. `vth plugins entry`
reads it too for a version that is not on this computer; an installed one is read from your disk.

Installing a package runs its code with your rights, as `pip install` by hand does. Trust rests on
the source you type and the commit shown before pip runs.

A commit must be on a branch or a tag of the repository. A host can serve one that is not, such as a
commit of a fork, and vth refuses it: `<url> has no commit <commit> on a branch or tag`. Pin only a
commit you reviewed.

## 8. JS plugins

A JS plugin is a folder of static files shown as a tab in the app, in a browser sandbox with one
door, `postMessage` to the host ([Spec 41](../../specs/41_EXTENSION_INTERFACES.md) section 8). It
is installed with files only: **no pip, no build, no stage, and no plugin code runs on this
machine**.

```text
vth plugins install <owner>/<name> [--version <version>] [--dry-run]
vth plugins js-install <owner>/<name> --path <folder> [--dry-run]
vth plugins js-install <owner>/<name> --url https://<host>/<owner>/<repo> [--folder <folder>] [--commit <40-hex commit>] [--dry-run]
vth plugins js-remove <owner>/<name>
vth plugins js-list [--json]
```

* A plugin's id is `<owner>/<name>`: the owner's login and the `name` of its `vth-plugin.json`
  (lower-case letters, digits and hyphens, at most 48 characters); `js-install` needs it in full.
  `install` takes the plugin from the catalog (section 10), an address or a folder (section 2);
  `js-install` reads `--url` and `--path` by the same rules, for a page only.
* The manifest `vth-plugin.json` (`schema`, `name`, `title`, `version`, `entry`, `icon`,
  `host_api`, `permissions`, `connect`, `sends`) is checked with the same code the host uses. `entry`
  is a relative path to an `.html` file in the folder; `connect` lists exact `wss://host` or
  `https://host` origins.
* vth refuses a plugin that holds a symbolic link, a submodule (or a `.gitmodules` anywhere in the
  commit), a `filter=lfs` attribute, a file that is not `.html .js .css .json .svg .png .woff2` or
  `.txt`, a file name outside letters, digits, `.`, `_` and `-`, more than 500 files or more than
  5 MB in total, a missing or invalid manifest, or a manifest `name` that is not the one you typed.
* **Before anything is copied** vth prints the source, the exact commit, the title, version,
  `permissions`, `connect` origins and `sends`, and a `checks:` line with the counts of files,
  bytes, file types, symbolic links and submodules. `--dry-run` stops there and copies nothing.
* `--dry-run` clones and checks, installs nothing and takes no lock; it has the same terminal-only
  rule as the install. It keeps the manifest, the exact commit and the counts in one small file,
  `~/.vector-trading/plugins-js/.reviews/<owner>.<name>.json`, which the next `--dry-run` of that id
  replaces and a real `js-install` of it deletes; `js-list` shows it under `reviews`. When a check
  fails, the dry run exits 1 and names each failed check (`symlinks`, `types`, `size`, `files` or
  `entry`), and the review keeps those problems. A missing or invalid manifest, a submodule or
  `.gitmodules` in the commit, and a `filter=lfs` attribute fail the dry run without a review.
* The files are copied to `~/.vector-trading/plugins-js/<owner>/<name>/<version>/` in a temporary
  sibling folder that is renamed into place, under the same lock as the Python changes;
  `install.json` in it records the source, and `current.json` beside the versions names the one
  the app shows. Earlier versions stay for `js-use` (section 10). A JS change needs no restart. The
  tab opens at `/plugins/<owner>/<name>`; the old address `/plugins/js/<name>` replaces itself with
  it.
* The same URL and commit as installed is `unchanged`: nothing is cloned or copied. A `--path` is
  always copied again. A version number that came from one commit is not installed again from
  another.
* `js-list` runs everywhere and reads only the files on disk: each plugin is `ok`, or `broken`
  with the error when its manifest no longer validates, its entry file is gone or this host does
  not serve its `host_api`. With `--json` it returns `installed` (each plugin with its manifest,
  source, commit, install time and the counts of the install checks), `reviews` (the dry runs
  kept for a decision) and `items` (the first, flat form); the fields are in
  [Spec 41](../../specs/41_EXTENSION_INTERFACES.md) section 9.3.
* The git settings, the environment rule (no `VT_*` variable reaches git), the terminal-only rule
  of section 4 and the git sign-in of section 5 are the same as for Python packages. `js-install`
  contacts only the host of the URL you typed and runs no pip, so the pip and package-code parts of
  section 7 do not apply to it.

## 9. Write your own

Four short guides, ten steps each, start from a template folder of a community repository:
[your first data source](../extending/data-source.md),
[execution algorithm](../extending/execution-algo.md), [broker](../extending/broker.md) and
[JS plugin](../extending/js-plugin.md). A fifth page shows
[a chat harness](../extending/harness.md). [Publish, release and update](../extending/releases.md)
gives the ids, how a version is released or yanked, and the commands below.

## 10. Versions from the catalog

vth reads the catalog, the root `index.json` of the community repository it ships with, and
installs an entry by its id at its latest version or at `--version`. With the catalog it reads
`releases.json` of the same repository, which says when each version was released:

```text
vth plugins install <id> [--version <version>] [--allow-yanked] [--dry-run]
vth plugins update <id> [--version <version>] [--accept-changes]
vth plugins pin <id> [<version>]
vth plugins unpin <id>
vth plugins catalog [--kind profile|connector|dataset|execution|page|harness|execution-profile|all]
vth plugins entry <id> [--version <version>]
vth plugins js-versions <owner>/<name>
vth plugins js-outdated
vth plugins js-use <owner>/<name> <version>
vth plugins js-prune <owner>/<name>
```

* `<id>` is `<owner>.<slug>` for a package and `<owner>/<name>` for a JS plugin, a profile or a
  dataset; the other names of [the names of plugins](#the-names-of-plugins) work too.
* `vth plugins catalog --json` gives `released_at` for every version: when it was released (UTC), or
  `null` when the repository does not say.
* A package: `update` moves to the latest version, `pin` holds it there until `update --version`
  names another, and `install --version` with an older version rolls back. `list` shows `latest`,
  `update_available`, `pinned` and `yanked`.
* A JS plugin keeps the versions it installed: `install` without `--version` takes the latest and
  makes it current, `js-versions` lists the catalog's versions against the installed ones,
  `js-use` switches back to an installed version, `pin` keeps the current one, and `js-prune` deletes all but the
  current and the previous one.
* A JS plugin installed from the catalog updates from it: `update <id>` and `js-update <id>` take
  the latest (or `--version` / `--to`) through the same checks and 5 MB cap as `install`, and keep
  the old version for `js-use`; `js-update --all` updates every plugin that is not pinned and
  reports each one, with its own error when one could not be updated.
* `catalog` lists every entry of the catalog, of every kind or of one `--kind` (`connector` for
  the broker packages alone; the former `js`, `source` and `python` still work), with its name, id,
  kind, tier (`official` or `community`), whether it is installed and at which version, its
  latest version and the hosts it reaches; it is the listing of the Plugins page (`GET /api/v1/plugins/catalog`). It changes nothing and reads the catalog
  through the same local copy, so it reaches no host but the catalog's.
* `entry <id> [--version <version>]` shows one version of an entry: the text of its `README.md`, its
  change log (`changelog`, and `changes` with one note per version) and what it needs (`needs`: the
  hosts, the permissions, the credentials and what its author says it sends, from the manifest of
  that version). A dataset recipe also has its `recipe`: the downloads it runs, their hosts and the
  limits. `needs` and `recipe` are `null` when that manifest cannot be read, and `recipe` for every
  other kind. An installed version answers
  from this machine; any other reads its files from the catalog's host.
* `js-outdated` compares every installed JS plugin with the catalog (latest, yanked, whether an
  update adds a permission or a host). It changes nothing and runs from any terminal or program.
* A yanked version installs only when named with `--version` and `--allow-yanked`.
* Every package is built from its source at the catalog's commit. A catalog line that still lists
  prebuilt wheels is read, and the wheels are ignored: nothing compiled is fetched or installed.
* vth reads four versions of the catalog: version 1; version 2, whose entries sit at
  `<kind>/<owner>/<name>/<version>/` and whose listing comes from each entry's `README.md`;
  version 3, where every version is a release with its commit and the code is in the entry's `src/`; and
  version 4, which is version 3 with chat harnesses. In version 4 a plugin of a kind that your vth does not
  know is left out and counted (`left_out` with `--json`): `catalog` then says `1 more plugin is of a kind
  that this vth does not know yet: an update of vth would show it.`
  A catalog of a later version is refused with `needs a newer vth`: upgrade vth to read it. Until
  then the last copy is shown as offline (with none, the catalog is unavailable) and what is
  installed keeps working.
* With a version 3 or 4 catalog every kind is read at the commit of its release, so an older version
  installs also when its files are no longer at the head of the repository. When the release states
  another version than the catalog, the install stops: `<id> <version>: the release at <commit>
  states <other>; nothing was changed`.
* By click: the change API runs these changes for the page on this machine (section 4); the
  Plugins page's buttons for it are not built yet, so the page shows the command to copy.

## 11. Migrate to the kinds of today

```text
vth plugins migrate [--json]
```

`migrate` moves what an older vth wrote to the names of the kinds of today:

* the install records of profiles from `~/.vector-trading/plugins/profiles/` to `plugins/profile/`,
  and of datasets from `plugins/datasets/` to `plugins/dataset/`;
* `pins.json` from `vt.plugins.pins.v1` (`python` and `js` tables) to `vt.plugins.pins.v2`
  (`connector`, `dataset`, `execution`, `page` and `harness` tables). A pin whose package is neither installed
  nor in the local copy of the catalog stays where it is and is still read (`unplaced`).

It runs on a terminal only, under the plugin lock, sends nothing and changes no installed package.
Run it twice and the second run says `unchanged`. You do not have to run it: vth reads the former
folders and the v1 file too. When the new folder already holds another file of the same name, the
former one is `kept` and named, and you delete the one you do not want.

```text
$ vth plugins migrate
profile record vn30_futures.json: moved to /home/me/.vector-trading/plugins/profile/vn30_futures.json
dataset record vn30-daily.json: moved to /home/me/.vector-trading/plugins/dataset/vn30-daily.json
pins: /home/me/.vector-trading/plugins/pins.json is vt.plugins.pins.v2
Kind     File               Action  Folder of the kind
profile  vn30_futures.json  moved   /home/me/.vector-trading/plugins/profile/vn30_futures.json
dataset  vn30-daily.json    moved   /home/me/.vector-trading/plugins/dataset/vn30-daily.json

status         changed
pins           vt.plugins.pins.v2
pins sorted    -
pins unplaced  -
```

The lines before the table are the notices, on stderr. `--json` gives `vt.plugins.migrate.v1`:
`{status, moved, kept, pins: {schema, sorted, unplaced}}`, where each row of `moved` and `kept` is
`{kind, file, from, to}` ([07 §4](07_json_schemas.md)).

To go back to an older vth, move the files back (`plugins/profile/*.json` to `plugins/profiles/`,
`plugins/dataset/*.json` to `plugins/datasets/`) and pin again: an older vth reads a v2
`pins.json` as no pins. The catalog cannot be rolled back in place, because vth refuses a catalog
whose revision is lower than the one it has.

## 12. The plugins you need

Connectors, data sources, market profiles, algorithms, chat harnesses and execution profiles are plugins. When something needs one
that is not installed, the message names it and the command:

```text
The connector 'dnse-sandbox' is in the plugin 'equitysi/dnse-sandbox'. Run: vth plugins install equitysi/dnse-sandbox
```

Two commands install more than one plugin:

```text
vth plugins install --missing [--dry-run] [--yes]                                        # what this home uses and does not have
vth plugins install --starter [crypto|vietnam|global|execution|chat] [--dry-run] [--yes] # a starter group, or all five
```

* `--missing` reads this home only: the connectors of your accounts, the data sources of your datasets,
  follows and scheduled downloads, the market profiles of your alphas, strategies and own profiles, and the
  algorithms and profiles your schedules name, and the harnesses of your bots, schedules, chats and chat
  default. It installs the plugins of these and no others. An id that
  no plugin of the list serves is printed with the place that uses it.
* Both show every plugin with its version, the hosts it reaches, what it sends and the credentials it asks
  for, then ask once. `--dry-run` only shows the list. `--yes` skips the question. After a no or a Ctrl-C
  at the question, nothing is installed. Up to six plugins are read at the same time.
* The plugins install one after the other. When one fails the others still install, and the command ends
  with exit code 1. A Ctrl-C between them ends the command and names the ones that were installed. The end
  says whether a restart is needed.
* A plugin that is not in the catalog yet is shown as such and skipped.
* The group `chat` has the nine chat harnesses. It takes those whose program is on this computer, and
  `equitysi/claude-code`, `equitysi/codex` and `equitysi/antigravity` when none is found. vth itself has no
  chat harness: without one, a chat says `No chat harness is installed. Run: vth plugins install --starter chat`,
  and a chat, a bot or a schedule whose harness is missing names its plugin in the same way as above.
* They run where `install` runs: on your own terminal (section 4).

`vth doctor` names the plugins this home misses. An upgrade of vth installs none by itself: your accounts,
credentials, limits, bots, schedules and chats stay, and `vth plugins install --missing` brings back what they need.
`vth examples setup` offers the plugins of its accounts and those of the group `chat`, with one question for all.

On the web, a connector whose plugin is missing has an Install button on the Connectors page, and the
Plugins page has the button Starter plugins. Each plugin opens its review, and nothing is installed before
you confirm it.

The Docker image and the desktop app can include plugins, each at a fixed commit
([Run the site in Docker](../docker.md#plugins-in-the-image)). `vth plugins list` shows them as `included`.
