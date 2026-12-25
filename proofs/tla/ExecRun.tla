------------------------------ MODULE ExecRun ------------------------------
(* Is a recorded run of the real runtime a behaviour of the model? Every line *)
(* of the file named by RUN must be one action with the recorded values. The  *)
(* gate reads the two messages of Judge: keep their words.                    *)
EXTENDS ExecRules, Sequences, TLC, TLCExt, Json, IOUtils

Run == ndJsonDeserialize(IOEnv.RUN)
Planned == Run[1].slices    \* N in run.cfg
VARIABLE line
E == Run[line]
Is(name) == line <= Len(Run) /\ E.event = name
Child == E.child \in Slices /\ E.child = next

Decided ==
  \/ E.answer = "send" /\ Send
  \/ E.answer = "wait" /\ Wait
  \/ E.answer = "finish" /\ Finished
  \/ E.answer = "refuse" /\ Refuse
  \/ E.answer = "wrong" /\ Deviate

Submitted ==
  /\ Child
  /\ \/ E.answer = "sent" /\ Sent
     \/ E.answer \in {"duplicate", "other"} /\ Duplicate /\ answer' = E.answer
     \/ E.answer = "cap" /\ CapRefusal
     \/ E.answer = "error" /\ VenueError
     \/ E.answer = "halted" /\ Halted
  /\ E.placed = (orders'[E.child] > orders[E.child])
  /\ E.units = units'[E.child] - units[E.child]
  /\ E.journaled = (known'[E.child] # "new")

Written ==
  \/ E.row = "plan" /\ PlanRow /\ disk' = E.content
  \/ E.row = "run_started" /\ Begin
  \/ E.row = "slice_priced" /\ Child /\ PricedRow
  \/ E.row = "slice_sent" /\ Child /\ answer = "sent" /\ Row
  \/ E.row = "slice_duplicate" /\ Child /\ answer = "duplicate" /\ Row
  \/ E.row = "slice_skipped" /\ Child /\ answer = "cap" /\ Row
  \/ E.row = "slice_failed" /\ Child /\ FailedRow
  \/ E.row = "cancel_sent" /\ E.child \in Slices /\ gone[E.child] /\ CancelRow
  \/ E.row = "run_stopped" /\ Stop
  \/ E.row = "run_done" /\ Finish /\ state' = "DONE"
  \/ E.row = "run_expired" /\ Finish /\ state' = "EXPIRED"

(* After its last row a run only reads and reports, so nothing of the model may change. *)
Over == at = "off" /\ UNCHANGED vars

Logged ==
  \/ Is("parent") /\ line = 1 /\ byPlan = E.by_plan /\ UNCHANGED vars
  \/ Is("start") /\ Start(E.content)
  \/ Is("refused") /\ Conflict
  \/ Is("row") /\ Written
  \/ Is("snapshot") /\ Snapshot
  \/ Is("decide") /\ Decided
  \/ Is("look") /\ Look /\ look' = (IF E.halted THEN "halted" ELSE "clear")
  \/ Is("handed") /\ Child /\ HandOver
  \/ Is("submit") /\ Submitted
  \/ Is("cancel") /\ E.child \in Slices /\ Cancel(E.child) /\ answer' = E.answer
  \/ Is("read") /\ ((ReadFails /\ answer' = E.answer) \/ ReportFails \/ Over)
  \/ Is("raised") /\ (Raise \/ Over)
  \/ Is("crash") /\ ((Crash /\ torn' = (torn \/ E.torn)) \/ Over)
  \/ Is("report") /\ state = E.state /\ (Report \/ Over) /\ said' = E.filled
  \/ Is("fill") /\ E.child \in Slices /\ Fill(E.child)
  \/ Is("halt") /\ Halt
  \/ Is("resume") /\ Resume
  \/ Is("window") /\ WindowEnds

RunSpec == Init /\ line = 1 /\ [][Logged /\ line' = line + 1]_<<vars, line>>

Judge ==
  LET taken == TLCGet("stats").diameter - 1 IN
  IF taken = Len(Run) THEN PrintT("RUN ACCEPTED, events " \o ToString(taken))
  ELSE PrintT("RUN REFUSED at event " \o ToString(taken + 1) \o ": " \o ToString(Run[taken + 1]))
=============================================================================
