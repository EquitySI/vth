--------------------------- MODULE LiveLimitRun ---------------------------
(* Is a recorded run of the real session on a venue where orders rest a      *)
(* behaviour of the model? Every line of the file named by RUN must be one   *)
(* action with the recorded values. The gate reads the two messages of Judge: *)
(* keep their words.                                                          *)
EXTENDS LiveLimit, Sequences, TLC, TLCExt, Json, IOUtils

Run == ndJsonDeserialize(IOEnv.RUN)
RunBars == Run[1].bars      \* Bars and N in limit_run.cfg
RunOrders == Run[1].orders
VARIABLE line
E == Run[line]
Is(name) == line <= Len(Run) /\ E.event = name
Order == <<E.bar, E.number>>
IsThis == Order = This

(* The state file: what it says of which bar. *)
Written ==
  \/ E.state = "deciding" /\ Claim /\ bar = E.bar /\ Anew
  \/ E.state = "skipped" /\ Skip(E.bar) /\ Anew
  \/ E.state = "done" /\ Done /\ bar = E.bar /\ Same
  \/ E.state \in {"failed", "unsettled"} /\ Failed /\ bar = E.bar /\ shown' = E.state /\ Same
  \/ E.state = "failed" /\ Mark /\ claimed = E.bar /\ Same

Answered ==
  \/ E.said = "acked" /\ Acked
  \/ E.said \in {"rejected", "error"} /\ Refused(E.said)

(* The account is also read after the settling and until a lost venue is back, whether a bar waits *)
(* or not. That changes nothing, and it never happens while an order has no known result. *)
Reads ==
  /\ ~Open
  /\ \/ E.good /\ \E b \in 1..Bars : ReadClear(b)
     \/ at \in {"idle", "ready"} /\ UNCHANGED lvars

(* What the venue listed is what rests there. *)
Listed == {<<E.orders[i][1], E.orders[i][2]>> : i \in DOMAIN E.orders}

CancelTold ==
  \/ E.said = "clear" /\ CancelAnswered(TRUE)
  \/ E.said = "unclear" /\ CancelAnswered(FALSE)
  \/ E.said = "not sent" /\ CancelStays

Logged ==
  \/ Is("world") /\ line = 1 /\ UNCHANGED lvars
  \/ Is("bar") /\ BarCloses /\ newest' = E.bar /\ Same
  \/ Is("start") /\ Start /\ Anew
  \/ Is("find") /\ at = "idle" /\ Order \in Orders /\ ~Known(Order) /\ UNCHANGED lvars
  \/ Is("settled") /\ Order \in Orders /\ Settle(Order) /\ Same
  \/ Is("read") /\ Reads
  \/ Is("read_again") /\ (IF E.good THEN Decide ELSE DecideFails) /\ Same
  \/ Is("state") /\ Written
  \/ Is("reserve") /\ Reserve /\ IsThis /\ Same
  \/ Is("submit") /\ SendRests(E.arrives) /\ IsThis
  \/ Is("answer") /\ Answered /\ IsThis /\ Same
  \/ Is("fill") /\ Order \in Orders /\ Ends(Order)
  \/ Is("open") /\ Look(E.doubt) /\ Listed = {o \in Orders : rests[o]}
  \/ Is("mark") /\ MarkIt(Order)
  \/ Is("cancel") /\ CancelLeaves(E.gone) /\ one = Order
  \/ Is("cancel_row") /\ CancelTold /\ one = Order
  \/ Is("unmark") /\ UnmarkIt /\ one = Order
  \/ Is("stop") /\ Stop /\ Anew
  \/ Is("crash") /\ Crash /\ Anew

RunSpec == LInit /\ line = 1 /\ [][Logged /\ line' = line + 1]_<<lvars, line>>

Judge ==
  LET taken == TLCGet("stats").diameter - 1 IN
  IF taken = Len(Run) THEN PrintT("RUN ACCEPTED, events " \o ToString(taken))
  ELSE PrintT("RUN REFUSED at event " \o ToString(taken + 1) \o ": " \o ToString(Run[taken + 1]))
=============================================================================
