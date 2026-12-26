-------------------------- MODULE LiveSessionRun --------------------------
(* Is a recorded run of the real session a behaviour of the model? Every line *)
(* of the file named by RUN must be one action with the recorded values. The  *)
(* gate reads the two messages of Judge: keep their words.                    *)
EXTENDS LiveSession, Sequences, TLC, TLCExt, Json, IOUtils

Run == ndJsonDeserialize(IOEnv.RUN)
RunBars == Run[1].bars      \* Bars and N in live_run.cfg
RunOrders == Run[1].orders
VARIABLE line
E == Run[line]
Is(name) == line <= Len(Run) /\ E.event = name
Order == <<E.bar, E.number>>
IsThis == Order = This

(* The state file: what it says of which bar. *)
Written ==
  \/ E.state = "deciding" /\ Claim /\ bar = E.bar
  \/ E.state = "skipped" /\ Skip(E.bar)
  \/ E.state = "done" /\ Done /\ bar = E.bar
  \/ E.state \in {"failed", "unsettled"} /\ Failed /\ bar = E.bar /\ shown' = E.state
  \/ E.state = "failed" /\ Mark /\ claimed = E.bar

Answered ==
  \/ E.said = "acked" /\ Acked
  \/ E.said \in {"rejected", "error"} /\ Refused(E.said)

(* The account is also read after the settling and until a lost venue is back, whether a bar waits *)
(* or not. That changes nothing, and it never happens while an order has no known result. *)
Reads ==
  /\ ~Open
  /\ \/ E.good /\ \E b \in 1..Bars : Read(b)
     \/ at \in {"idle", "ready"} /\ UNCHANGED vars

Logged ==
  \/ Is("world") /\ line = 1 /\ UNCHANGED vars
  \/ Is("bar") /\ BarCloses /\ newest' = E.bar
  \/ Is("start") /\ Start
  \/ Is("find") /\ at = "idle" /\ Order \in Orders /\ ~Known(Order) /\ UNCHANGED vars
  \/ Is("settled") /\ Order \in Orders /\ Settle(Order)
  \/ Is("read") /\ Reads
  \/ Is("read_again") /\ (IF E.good THEN Decide ELSE DecideFails)
  \/ Is("state") /\ Written
  \/ Is("reserve") /\ Reserve /\ IsThis
  \/ Is("submit") /\ Send /\ IsThis
  \/ Is("answer") /\ Answered /\ IsThis
  \/ Is("stop") /\ Stop
  \/ Is("crash") /\ Crash

RunSpec == Init /\ line = 1 /\ [][Logged /\ line' = line + 1]_<<vars, line>>

Judge ==
  LET taken == TLCGet("stats").diameter - 1 IN
  IF taken = Len(Run) THEN PrintT("RUN ACCEPTED, events " \o ToString(taken))
  ELSE PrintT("RUN REFUSED at event " \o ToString(taken + 1) \o ": " \o ToString(Run[taken + 1]))
=============================================================================
