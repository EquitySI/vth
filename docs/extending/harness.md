# Your chat harness as a plugin

**Install only from a repository you trust: a package is code that runs with your rights, and its hosts are a declaration to review, not a wall.**

A chat harness is the program of a coding agent that you talk to in `vth chat`, the web page and the
apps. A harness plugin says how that program is called and what its output means. It is one pure Python
class: the core finds the program, starts it, stops it and guards the keys. You do not write a process, a
thread or a timer.

The contract is [Spec 29](../../specs/29_CHAT_HARNESSES.md) section 10, the manifest is
[Spec 41](../../specs/41_EXTENSION_INTERFACES.md) section 5.4, the package commands are
[`vth plugins`](../cli/14_plugins.md), and ids, releases and updates are in
[Publish, release and update](releases.md). This page makes a plugin for a made-up program,
`demo-agent`, that prints one JSON record a line. `<you>` is your GitHub login in lower case.

## 1. Look at your program first

You need three things, all from the program's own help and output:

* the words that send one message **without a question to the person** and print the answer as lines, such as
  `demo-agent run --json "<message>"`;
* the words that go on with a conversation, and the record that names its id;
* what the program prints and which code it exits with when it fails, also when nobody is signed in.

vth never signs in to a program. A person does that once, with the program itself.

## 2. The folder

```text
harness/<you>/demo/
  README.md                       the listing and the description
  LICENSE
  pyproject.toml                  the manifest
  src/vth/community_<you>/demo/__init__.py    the class
  tests/harness_answers.json      saved turns of the program
  assets/                         pictures of the README, optional
```

A `-` in your login or in the name is a `_` in the import path. The community repository has a template of this
folder; the files of this page work too.

## 3. The manifest

```toml
[project]
name = "alice.demo"
version = "0.1.0"
description = "Demo Agent in the chat."
requires-python = ">=3.11"
license-files = ["LICENSE", "pyproject.toml"]

[build-system]
requires = ["setuptools>=77"]
build-backend = "setuptools.build_meta"

[tool.setuptools.packages.find]
where = ["src"]

[project.entry-points."vector_trading.harnesses"]
demo-agent = "vth.community_alice.demo:DemoAgent"

[tool.vth]
kind = "harness"
contract_revision = 1
hosts = []
sends = "Your messages, the files you attach and what the agent reads, to the vendor of demo-agent."

[tool.vth.harness]
programs = ["demo-agent"]
settings = { folder = ".demo-agent", file = "settings.json", fields = ["model"] }
```

* **The name of the entry point is the harness name**, the one in `vth chat send --harness demo-agent`. When two
  installed packages have the same name, neither runs. The names `claude`, `codex`, `agy`, `devin`, `grok`,
  `omp`, `opencode`, `pi` and `qwen` belong to the plugins of the starter group `chat`: no other package serves them.
* `hosts` is empty: your class contacts nobody. `sends` is required and says what **the program** sends and to
  whom. A person reads it before the yes.
* `[tool.vth.harness]` names each program that may be started, each variable you set for it (`environment`), and
  the settings file you want read, with its fields. The check refuses a class that asks for more.
* `pyproject.toml` stands in `license-files`, so that it is in the installed package too.

## 4. The class

```python
"""Demo Agent in the chat."""

import json
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from vector_trading.services.chat.harness_contract import (
    Answer,
    ChatHarness,
    Conversation,
    Event,
    Failure,
    Model,
    Settings,
    Start,
    Text,
    Turn,
    Usage,
    word_of,
)

SIGNED_OUT = "Demo Agent is not signed in. Run 'demo-agent login'."


class Lines:
    """The output of one turn."""

    def __init__(self) -> None:
        self._error = ""

    def line(self, text: str) -> Iterator[Event]:
        try:
            record = json.loads(text)
        except (ValueError, RecursionError):
            return
        if not isinstance(record, dict):
            return
        if isinstance(record.get("session"), str):
            yield Conversation(record["session"])
        if isinstance(record.get("text"), str):
            yield Text(record["text"])
        if isinstance(record.get("usage"), dict):
            yield Usage(record["usage"])
        if isinstance(record.get("error"), str):
            self._error = record["error"]

    def end(self, code: int, errors: str) -> Answer | Failure:
        if self._error == "signed_out":
            return Failure(sentence=SIGNED_OUT)
        if self._error or code != 0:
            return Failure("exit", self._error or errors)
        return Answer()


class DemoAgent(ChatHarness):
    name = "demo-agent"
    display_name = "Demo Agent"
    programs = ("demo-agent",)
    models = (Model("demo-1"), Model("demo-2"))
    default_model = "demo-1"
    settings = Settings(".demo-agent", "settings.json", ("model",))
    login_hint = "demo-agent login"
    sentences = (SIGNED_OUT,)
    sign_in_sentences = (SIGNED_OUT,)

    def models_of(self, settings: Mapping[str, Any]) -> tuple[str | None, Sequence[Model]]:
        return settings.get("model"), ()

    def start(self, turn: Turn) -> Start:
        words = ["run", "--json"]
        if turn.model:
            words += ["--model", turn.model]
        if turn.conversation_id:
            words += ["--resume", turn.conversation_id]
        return Start([*words, *turn.extra_words, word_of(turn.message)])

    def reader(self, turn: Turn) -> Lines:
        return Lines()
```

* **`start`** gives the words after the program's name. `word_of` keeps a message that starts with `-` from being
  read as an option.
* **`line`** gets one line of output and yields what it means. Yield nothing for a line you do not know: a program
  prints new records after an update. Never raise.
* **`end`** gives exactly one `Answer` or one `Failure`. The sentence in `sentences` is the only text of yours that
  is stored; `detail` is shown once, cleaned of anything that looks like a secret.
* **The conversation.** `Conversation` tells the id at once, so the next message goes on with it even after a stop or
  a failure. Use it only when your program can go on with a turn that was cut off. When it cannot, give the id in
  `Answer(conversation=...)`: after a stop or a failure the chat stays on the conversation it had.
* There is more in the contract, each with its own sentence there: `Thinking`, `Tool`, `Agent` and `Notice` for the
  steps, `Connection` for a program that tries to connect, `accepts_files`, `accepts_provider`, `efforts` and
  `home_variable`.

### A program that lists its models

`models_words` are the words that print the list, and `parse_models` reads what they print. These lines go into the
class above; `settings` takes the place of the one there:

```python
    models_words = ("models", "--json")
    models_limit = 20  # seconds; 10 when you say nothing
    settings = Settings(".demo-agent", "settings.json", ("model",), models=("model",))
    models_file = Settings(
        ".demo-agent", "cache/models.json",
        ("models.*.id", "models.*.default", "models.*.efforts.*"),
        models=("models.*.id",),
    )

    def parse_models(self, output: str) -> Sequence[Model]:
        return [
            Model(
                m["id"],
                efforts=tuple(m["efforts"]) if "efforts" in m else None,
                is_default=m.get("default") is True,
            )
            for m in json.loads(output)["models"]
        ]

    def no_models(self, output: str, errors: str) -> Failure | None:
        return Failure(sentence=SIGNED_OUT) if "not signed in" in output + errors else None
```

* **`Model.efforts`** is `None` when the program does not say which efforts a model takes: it gets those of your class.
  An empty list says that it takes none. When your program never says it, set `lists_efforts = False`.
* **The default mark** is on the model that a turn without a model gets: that of the person's settings (`models_of`),
  else your `default_model`, else the one with `is_default`.
* **`no_models`** says why there is no list, when the program itself says it. Otherwise vth does: it did not answer, it
  listed none, or it ended with an error.
* **`models_file`** is the place where the program keeps the same list, in the folder of `settings`. vth reads it only
  when the command gives no list. `parse_models` gets the fields you declared, each in its place, as JSON text; it
  never gets the file. Leave it out when your program keeps no such file.
* **`models`** of a `Settings` names the fields that hold the name of a model. Without it a long name, such as
  `accounts/x/models/qwen3-coder-480b-a35b-instruct`, is left out, because it is as long as a key.

A `models_file` stands in the manifest too, and the person reads it before the yes:

```toml
[tool.vth.harness.models_file]
folder = ".demo-agent"
file = "cache/models.json"
fields = ["models.*.id", "models.*.default", "models.*.efforts.*"]
```

**What your class never gets:** the value of a key, the environment, an account, the chats, the path of the
home. In a turn on a model of the person's own provider it gets the provider with the **name** of the variable that
holds the key, and passes that name to the program; in every other turn `turn.provider` is `None`. Of the
program's files it gets the fields you declared.

**What it may not do:** start a process, open a file or a socket, use a thread, read the environment or a clock.
The check reads your source and refuses the import. A class that only declares and translates needs none of them.

## 5. The saved turns

`tests/harness_answers.json` holds a few turns: what goes in, what the program printed, and what your class makes
of it. Make the lines up, or clean them: no key, account, name or path of a person belongs in this file.

```json
{
  "schema": "vt.harness.answers.v1",
  "harness": "demo-agent",
  "turns": [
    {
      "name": "an answer",
      "turn": {"message": "What is momentum?", "model": "demo-2"},
      "output": [{"session": "s-1"}, {"text": "A price "}, {"text": "that goes on."}],
      "exit_code": 0,
      "words": ["run", "--json", "--model", "demo-2", "What is momentum?"],
      "environment": {},
      "folder": null,
      "opened": ["s-1"],
      "events": [
        {"event": "delta", "text": "A price "},
        {"event": "delta", "text": "that goes on."},
        {
          "event": "result", "conversation_id": "s-1", "response": "A price that goes on.",
          "usage": null, "status": "SUCCESS"
        }
      ],
      "failure": null
    },
    {
      "name": "nobody is signed in",
      "turn": {"message": "hello", "conversation_id": "s-1"},
      "output": [{"error": "signed_out"}],
      "exit_code": 1,
      "words": ["run", "--json", "--resume", "s-1", "hello"],
      "environment": {},
      "folder": null,
      "opened": [],
      "events": [],
      "failure": {
        "error": "ConfigError",
        "message": "Demo Agent is not signed in. Run 'demo-agent login'."
      }
    }
  ]
}
```

Have at least: an answer, a turn that goes on with a conversation, each kind of step your program prints, and each
way it fails. `opened` holds the ids that `Conversation` told while the turn ran, so it is empty for a class that gives the
id in its `Answer`.

When your program lists its models, save its lists too, beside `turns`:

```json
{
  "lists": [
    {
      "name": "a list",
      "models": [{"models": [{"id": "demo-2", "efforts": ["low", "high"]}, {"id": "demo-3", "default": true}]}],
      "exit_code": 0,
      "efforts_of": ["demo-2", null],
      "words": ["models", "--json"],
      "environment": {},
      "source": "live",
      "items": [
        {
          "id": "demo-2", "name": "demo-2", "description": "", "is_default": false,
          "reasoning_levels": ["low", "high"], "context_window": null
        },
        {
          "id": "demo-3", "name": "demo-3", "description": "", "is_default": true,
          "reasoning_levels": [], "context_window": null
        }
      ],
      "efforts": [["low", "high"], []]
    },
    {
      "name": "nobody is signed in",
      "models": ["not signed in"],
      "exit_code": 0,
      "efforts_of": [null],
      "words": ["models", "--json"],
      "environment": {},
      "source": "live",
      "items": [],
      "efforts": [[]],
      "says": "is not signed in"
    }
  ]
}
```

`models` and `errors` are what the program prints, `home` has files of the home (`{".demo-agent/settings.json": "..."}`),
`harness_home` is the folder of `--harness-home`, and `efforts_of` names the models whose efforts are asked, `null` for
none. `items` are the models that vth shows, and `says` is a piece of the reason.

## 6. Check it

```text
python -m vector_trading.extensions.check --type harness --entry harness/<you>/demo
```

It runs offline and starts no program. It reads your source (`SYN-LINT`), plays the saved turns and lists, and then asks your
class about turns with damaged output (`CON-HARNESS`): the same turn must give the same words in two processes,
the reader must never raise, and the class may ask for nothing that the manifest does not state.

## 7. Try it

```text
vth plugins install <you>/demo --path harness/<you>/demo --dry-run
vth plugins install <you>/demo --path harness/<you>/demo
vth chat harnesses list
vth chat send --harness demo-agent "hello"
```

The dry run prints what a person reads before the yes: the program that is started with their rights, the settings
fields that are read, and `sends`. After the install, restart `vth serve` and the desktop app. An install is
typed on your own terminal; it installs no program and signs in nowhere.

When `vth chat harnesses list` does not show it as ready, its row says why: the program was not found, or the
package was refused, with the reason.

`vth plugins remove <you>/demo` names the bots, schedules, chats and the chat default that use the harness and
asks once. They are kept: after the removal a turn of theirs says which plugin to install, and **no other harness
answers in its place**.

## 8. Publish it

Open a pull request with your folder `harness/<you>/demo` and nothing else. How a version is released, updated and
yanked is in [Publish, release and update](releases.md).
