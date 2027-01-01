--------------------------- MODULE ExecProfileRun ---------------------------
(* Is a recorded run by an execution profile a behaviour of the model? Every  *)
(* line of the file named by RUN must be one action with the recorded values. *)
(* StartRunSpec is the same for commands that overlap and StartSpec, and      *)
(* BarRunSpec for the runs of a live session over bars and BarSpec.           *)
(* The gate reads the two messages of Judge: keep their words.                *)
EXTENDS ExecProfile, Sequences, TLC, TLCExt, Json, IOUtils

Run == ndJsonDeserialize(IOEnv.RUN)
Quantity == Run[1].qty      \* Q in profile_run.cfg
Made == Run[1].orders       \* N
CommandsOf == Run[1].commands   \* C in profile_start_run.cfg
SecondsOf == Run[1].seconds     \* Seconds
BarsOf == Run[1].bars           \* Bars in profile_bars_run.cfg
VARIABLE at_line     \* `line` is the send journal
E == Run[at_line]
Is(name) == at_line <= Len(Run) /\ E.event = name
Members(list) == {list[k] : k \in DOMAIN list}
Same == UNCHANGED <<vars, starts>>

Written ==
  \/ E.row = "plan" /\ PlanRow /\ first' = E.version
  \/ E.row = "started" /\ Begin
  \/ E.row = "order" /\ OrderRow(E.qty, E.last) /\ cur' = E.order
  \/ E.row = "sent" /\ E.order = cur /\ (IF E.known THEN SentRow(E.over) ELSE ~sure[cur] /\ Same)
  \/ E.row = "not_sent" /\ NotSentRow(E.order)
  \/ E.row = "filled" /\ E.filled <= filled[E.order] /\ at = "running" /\ Same
  \/ E.row = "settled" /\ SettledRow(E.order) /\ E.filled = told'[E.order]
  \/ E.row = "take_back" /\ TakeBackRow(E.order)
  \/ E.row = "taken_back" /\ closed[E.order] /\ Same
  \/ E.row = "waits" /\ at = "running" /\ Same
  \/ E.row = "done" /\ End("DONE") /\ said' = <<E.filled, E.unknown>>
  \/ E.row = "expired" /\ End("EXPIRED") /\ said' = <<E.filled, E.unknown>>
  \/ E.row = "stopped" /\ End("STOPPED") /\ said' = <<E.filled, E.unknown>>

Told(i) == IF i + 1 \in DOMAIN E.told THEN E.told[i + 1] ELSE 0

Logged ==
  \/ Is("run") /\ at_line = 1 /\ Same
  \/ Is("start") /\ Start(E.pick)
  \/ Is("refused") /\ Conflict
  \/ Is("row") /\ Written
  \/ Is("ask") /\ at = "running" /\ follows = E.version /\ Same
  \/ Is("open") /\ ReadOpen /\ seen' = Members(E.orders)
  \/ Is("fills") /\ ReadFills /\ \A i \in Orders : ~done[i] => told'[i] = Told(i)
  \/ Is("find") /\ Find(E.order)
  \/ Is("answer") /\ E.order = cur /\ Heard
  \/ Is("submit") /\ (IF E.says = "no" THEN NoSubmit ELSE Submit(E.says, E.placed, E.hides))
  \/ Is("cancel") /\ (IF E.says = "no" THEN NoCancel ELSE Cancel(E.says, E.lands))
  \/ Is("crash") /\ (Crash \/ (at = "off" /\ Same))     \* after the last row nothing is left to lose
  \/ Is("fill") /\ Fill(E.order, E.qty)
  \/ Is("show") /\ Show(E.order)
  \/ Is("land") /\ Land(E.order)
  \/ Is("lapse") /\ Lapse(E.order)
  \/ Is("halt") /\ Halt
  \/ Is("stop") /\ Stop
  \/ Is("update") /\ Update

RunSpec ==
  Init /\ at_line = 1 /\ [][Logged /\ at_line' = at_line + 1 /\ UNCHANGED bars]_<<vars, starts, bars, at_line>>

(* Whether the command was turned away by this step. *)
Turned(c) == sStep'[c] = "refused"
StartLogged ==
  \/ Is("run") /\ at_line = 1 /\ Same
  \/ Is("start") /\ SStart(E.cmd, E.named) /\ Turned(E.cmd) = ~E.got
  \/ Is("look") /\ SLook(E.cmd) /\ sRun'[E.cmd] = E.run
  \/ Is("lock") /\ sRun[E.cmd] = E.run /\ SLock(E.cmd) /\ Turned(E.cmd) = ~E.got
  \/ Is("second") /\ sRows[sRun[E.cmd]] = E.there /\ SSecond(E.cmd) /\ Turned(E.cmd) = ~E.got
  \/ Is("plan") /\ SBegin(E.cmd)
  \/ Is("again") /\ SAgain(E.cmd)
  \/ Is("send") /\ SSend(E.cmd)
  \/ Is("end") /\ SEnd(E.cmd)
  \/ Is("crash") /\ SCrash(E.cmd)
  \/ Is("tick") /\ STick

StartRunSpec ==
  /\ Init /\ at_line = 1
  /\ [][StartLogged /\ at_line' = at_line + 1 /\ UNCHANGED bars]_<<vars, starts, bars, at_line>>

(* The runs of a live session. `sym` is the symbol of a run or an order; the orders that the bar *)
(* driver found final without a row are told as `settle` before the next decision. The rows of a *)
(* run that a decision ended already, or of a dead process, change nothing.                       *)
Idle == UNCHANGED bars
BarLogged ==
  \/ Is("run") /\ at_line = 1 /\ Idle
  \/ Is("decide") /\ Decide([s \in Syms |-> E.want[s]])
  \/ Is("start") /\ BarStart(E.sym)
  \/ Is("submit") /\ (IF E.says = "no" THEN Idle ELSE BarSend(E.sym, E.qty, E.says, E.placed))
  \/ Is("fill") /\ BarFill(E.sym, E.qty)
  \/ Is("cancel") /\ (IF E.says = "no" THEN Idle ELSE BarCancel(E.sym, E.lands))
  \/ Is("lapse") /\ BarLapse(E.sym)
  \/ Is("settle") /\ BarSettle(E.sym)
  \/ Is("end") /\ (IF bRuns[E.sym].began = E.bar /\ bRuns[E.sym].side # "none" THEN BarEnd(E.sym) ELSE Idle)
  \/ Is("crash") /\ BarCrash
  \/ Is("back") /\ BarBack
  \/ Is("halt") /\ BarHalt
  \/ Is("stop") /\ BarStop

BarRunInit == StartInit /\ RunInit /\ BarBegins([s \in Syms |-> Run[1].has[s]])
BarRunSpec ==
  /\ BarRunInit /\ at_line = 1
  /\ [][BarLogged /\ at_line' = at_line + 1 /\ UNCHANGED <<vars, starts>>]_<<vars, starts, bars, at_line>>

Judge ==
  LET taken == TLCGet("stats").diameter - 1 IN
  IF taken = Len(Run) THEN PrintT("RUN ACCEPTED, events " \o ToString(taken))
  ELSE PrintT("RUN REFUSED at event " \o ToString(taken + 1) \o ": " \o ToString(Run[taken + 1]))
=============================================================================
