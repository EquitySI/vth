"""Reading the message of a hand-over from its shell command (``handover.read_send``)."""

from __future__ import annotations

import pytest

from vector_trading.services.chat.handover import Send, read_send
from vector_trading.services.chat.harness_contract import agent_of

SEND = "vth chat send --bot scout --new -- new "

#: command -> the agent and the message; None: the command does not hold it.
COMMANDS: dict[str, tuple[str, str | None]] = {
    # quotes
    SEND + "'Check it'": ("scout", "Check it"),
    SEND + '"say \\"hi\\" twice"': ("scout", 'say "hi" twice'),
    SEND + "'It'\\''s done'": ("scout", "It's done"),
    SEND + "$'one\\ttwo'": ("scout", "one\ttwo"),
    SEND + "pay\\ it": ("scout", "pay it"),
    SEND + '"pay \\$5 and \\`no\\`"': ("scout", "pay $5 and `no`"),
    SEND + "'pay $5'": ("scout", "pay $5"),
    SEND + '"pay 5$"': ("scout", "pay 5$"),
    # several lines
    SEND + '"line one\nline two"': ("scout", "line one\nline two"),
    SEND + "'first\n\nthird'": ("scout", "first\n\nthird"),
    SEND + '"joined \\\nline"': ("scout", "joined line"),
    # the ways to write the options and the prompt
    "vth chat send --bot=scout --new 'Check it'": ("scout", "Check it"),
    "vth chat send --new --bot=scout -m opus -r high 'go'": ("scout", "go"),
    "vth chat send --new --bot scout --model=opus --file a.csv go": ("scout", "go"),
    "vth chat send new 'go' --bot scout": ("scout", "go"),
    "/home/u/.venv/bin/vth chat send --bot scout --new go": ("scout", "go"),
    "cd /tmp && VT_X=1 vth chat send --bot scout --new go > out.log 2>&1": ("scout", "go"),
    "timeout 600 vth chat send --bot scout --new go; echo $?": ("scout", "go"),
    "vth chat send --bot scout --new go # --bot other": ("scout", "go"),
    # a wrapping shell
    "bash -lc 'vth chat send --bot scout --new -- new \"go on\"'": ("scout", "go on"),
    "/usr/bin/zsh -c \"vth chat send --bot scout --new 'go on'\"": ("scout", "go on"),
    "env LANG=C sh -c 'cd x && vth chat send --bot scout --new go'": ("scout", "go"),
    "bash -o pipefail -c 'vth chat send --bot scout --new go'": ("scout", "go"),
    "bash -lc \"vth chat send --bot scout --new '$TASK'\"": ("scout", None),
    # standard input
    SEND + "-": ("scout", None),
    "echo hello | vth chat send --bot scout --new": ("scout", None),
    "vth chat send --bot scout --new -- new - <<'EOF'\nit's the task\nEOF": ("scout", None),
    "vth chat send --bot scout --new - <<-END\n\tthe task\n\tEND\nls": ("scout", None),
    "vth chat send --bot scout --new <<< 'the task'": ("scout", None),
    "vth chat send --bot scout --new < task.md": ("scout", None),
    # a variable or a substitution
    SEND + '"$TASK"': ("scout", None),
    SEND + "${TASK}": ("scout", None),
    SEND + '"about $1 now"': ("scout", None),
    SEND + '"$(cat task.md)"': ("scout", None),
    SEND + "\"$(cat <<'EOF'\nit's (long)\nEOF\n)\"": ("scout", None),
    SEND + '"`date` report"': ("scout", None),
    # a command that was cut (an old row)
    SEND + '"a long mess…': ("scout", "a long mess…"),
    SEND + "'a long mess…": ("scout", "a long mess…"),
    "vth chat send --bot scout --new -- new": ("scout", "new"),  # what chat send would send
    # no bot, or a third word that ``chat send`` refuses
    "vth chat send s_0123456789ab 'go'": ("", "go"),
    "vth chat send s_0123456789ab": ("", None),
    "vth chat send --bot scout --new one two three": ("scout", None),
    # the first send that names an agent
    "vth chat send s_0123456789ab hi && vth chat send --bot scout --new go": ("scout", "go"),
    "vth chat send --bot scout --new a; vth chat send --bot quant --new b": ("scout", "a"),
}


@pytest.mark.parametrize("command", COMMANDS)
def test_the_message_of_a_command(command: str) -> None:
    assert read_send(command) == Send(*COMMANDS[command])


@pytest.mark.parametrize(
    "command",
    [
        "vth data list",
        "echo 'vth chat send --bot scout hi'",
        "git commit -m 'teach vth chat send --bot'",
        "grep -r 'chat send' docs",
        "vth chat sessions show s_0123456789ab",
        "bash -c 'vth data list'",
        "",
        "'",
    ],
)
def test_a_command_that_sends_nothing(command: str) -> None:
    assert read_send(command) is None


def test_a_plugin_learns_the_agent_from_the_same_reader() -> None:
    assert agent_of("bash -lc 'vth chat send --bot risk-bot hello'") == "risk-bot"
    assert agent_of("vth chat send --bot=risk-bot hello") == "risk-bot"
    assert agent_of("vth chat send s_0123456789ab hello") is None
    assert agent_of("vth chat send --bot $WHO hello") == "$WHO"
    assert agent_of("vth data list") is None
