# 14. `vth plugins`: the plugin packages

`vth plugins` lists, installs, updates and removes the two plugin packages of the product
([Spec 37](../../specs/37_PLUGIN_PACKAGES.md)). Schemas: [07 §4.49 and §4.50](07_json_schemas.md).

| Package | Kind | What it adds |
|---|---|---|
| `vector-trading-connectors` | `connectors` | The LIVE halves of the venue connectors (entry point group `vector_trading.connectors`). Live runs place orders through them. |
| `vector-trading-exec` | `execution` | External execution algorithms (entry point group `vector_trading.execution`). Exec runs choose child orders with them. |

No other package can be installed this way, and vth names no repository or host for either one:
you type the source every time, an `https://` git URL or a local folder.

## 1. `vth plugins list`

```text
vth plugins list [--json]
```

It runs everywhere: a terminal, the gateway, the desktop app and the web page. For each package it
shows whether it is installed, its version and source, whether it loads into this core (`ok`,
`broken` with the error, or `not_installed`) and what it provides: the `<id>:<ENVIRONMENT>` keys of
its connectors, or the names of its algorithms.

`list` sends nothing itself. When a package is installed, it starts one new Python process that
loads the installed packages, so their code runs.

`changes` says how plugins are changed on this machine: `terminal` (Linux and macOS), `by_hand`
(Windows, section 6) or `none` (the desktop app's bundled build, which cannot load plugin
packages). `cli` is the `vth` of this Python environment; start a copied command with it.

## 2. Install

```text
vth plugins install <name> --url https://<host>/<owner>/<repo> [--commit <40-hex commit>]
vth plugins install <name> --path <folder>
```

* `--url` must look like `https://<host>/<owner>/<repo>`: no user, password, query, fragment or
  spaces. Without `--commit`, vth asks git for the default branch head and shows the commit before
  pip runs. Pin the commit you reviewed with `--commit`.
* `--path` is a local folder with a `pyproject.toml` whose `[project].name` is the package name.
  Do not edit the folder while the install runs.

Before pip runs, vth reads the source: for a URL, its own clone of the commit from the host you
typed (nothing is checked out), for a folder, the folder itself. It then prints
`<name>: <url> at <commit>` (or `<name>: folder <path>`), builds the package into a temporary
stage, checks the stage in a new Python process, and only then installs it and checks it again. A
stage that does not load ends with `status: check_failed`, exit code 1, and leaves the environment
as it was.

```text
vth plugins install vector-trading-exec --url https://<host>/<owner>/<repo> --commit <commit>
vth plugins install vector-trading-exec --path ~/src/vector-trading-exec
```

## 3. Update and remove

```text
vth plugins update <name> [--commit <40-hex commit>]
vth plugins remove <name>
```

* `update` installs a git source again at its default branch head, or at `--commit`, and rebuilds
  a folder source from its folder. An editable install, an install by hand or from a package index,
  and a package that is not installed are refused.
* The same URL and commit as installed, when the package loads, is `unchanged`: nothing is cloned
  or built. Removing a package that is not installed is `unchanged` too.
* `remove` runs `pip uninstall` and checks that a new Python process no longer finds the package.

## 4. Who may change plugins, and restart

`install`, `update` and `remove` run only when a person types them on their own terminal (Linux or
macOS). The gateway, the desktop app, the web page, bots, the phone and programs that start vth are
refused. The web and desktop Plugins page builds the command for you to copy into a terminal.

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

## 7. Outbound data

What these commands send, as the owner allowed it:

> Outbound data (asked for by this issue): `vth plugins install` and `vth plugins update`, typed by a person on their own terminal, run that person's git and pip with the person's own settings, so their proxy, credentials and git programs (such as a credential helper, a hook, or a git filter other than Git LFS) work as in any git or pip command. (1) For an `--url` source, git contacts only the host of the `https://` URL the person typed: `git ls-remote`, a clone by vth that reads the commit's file list, `pyproject.toml` and all of the commit's `.gitattributes` files, and a clone by pip that checks out the default branch, then the commit, and builds it, with git's User-Agent and the person's git credentials for that host; vth makes git refuse redirects, submodules, Git LFS files, every protocol but https, and URLs that the person's git settings rewrite. (2) pip contacts the package indexes the person configured (by default `https://pypi.org/simple/`, with files from `https://files.pythonhosted.org`) and the file hosts they link to, only to download `setuptools`, the one build requirement vth accepts, with pip's standard User-Agent: the versions of pip, Python, the operating system (with its distribution, kernel and libc) and OpenSSL, of setuptools and the Rust compiler when installed, the CPU type, whether it looks like a CI run, and `PIP_USER_AGENT_USER_DATA` if the person set it; `--no-deps` stops runtime dependency downloads. (3) Building and checking the package run the package's own code, as every later load of it does, and vth does not limit what that code sends. `vth plugins remove` sends nothing; `vth plugins list` sends nothing itself and loads the installed packages, whose code (3) covers.

Installing a package runs its code with your rights, as `pip install` by hand does. Trust rests on
the source you type and the commit shown before pip runs.

A host can serve a commit that is on no branch or tag of the repository, so the URL alone does not
show that a typed `--commit` belongs to it; pin only a commit you reviewed.
