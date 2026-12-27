------------------------------ MODULE SendRun ------------------------------
(* Is a recorded run of the real service a behaviour of the model? Every line *)
(* of the file named by RUN must be one action with the recorded values. The  *)
(* gate reads the two messages of Judge: keep their words.                    *)
EXTENDS Send, Sequences, TLC, TLCExt, Json, IOUtils

Run == ndJsonDeserialize(IOEnv.RUN)
RunIds == Run[1].ids             \* Ids and Procs in send_run.cfg
RunProcs == Run[1].processes
VARIABLE event
E == Run[event]
Is(name) == event <= Len(Run) /\ E.event = name
Who == E.process

Looks ==
  /\ E.halted = halted
  /\ IF E.last THEN LastLook(Who) ELSE FirstLook(Who)

(* The answer is what the model says of this submit, or the wait for the lock is over. *)
Answered ==
  \/ at[Who] = "idle" /\ said[Who] = E.said /\ UNCHANGED vars
  \/ E.said = "busy" /\ GiveUp(Who)

Logged ==
  \/ Is("world") /\ event = 1 /\ UNCHANGED vars
  \/ Is("ask") /\ Ask(Who, E.id)
  \/ Is("take") /\ Take(Who)
  \/ Is("look") /\ Looks
  \/ Is("count") /\ Count(Who)
  \/ Is("read") /\ \E other \in BOOLEAN : Read(Who, other)
  \/ Is("line") /\ Write(Who)
  \/ Is("sync") /\ Sync(Who)
  \/ Is("folder") /\ Folder(Who)
  \/ Is("fails") /\ SyncFails(Who)
  \/ Is("submit") /\ Submit(Who) /\ id[Who] = E.id
  \/ Is("row") /\ Answer(Who, E.said)
  \/ Is("leave") /\ (Leave(Who) \/ Late(Who))
  \/ Is("told") /\ Answered
  \/ Is("crash") /\ Crash(Who, E.cut)
  \/ Is("power") /\ PowerCut(E.lost, E.half, {E.left[n] : n \in DOMAIN E.left})
  \/ Is("halt") /\ Halt
  \/ Is("resume") /\ Resume
  \/ Is("repair") /\ Repair
  \/ Is("delete") /\ Delete
  \/ Is("restore") /\ Restore

RunSpec == Init /\ event = 1 /\ [][Logged /\ event' = event + 1]_<<vars, event>>

Judge ==
  LET taken == TLCGet("stats").diameter - 1 IN
  IF taken = Len(Run) THEN PrintT("RUN ACCEPTED, events " \o ToString(taken))
  ELSE PrintT("RUN REFUSED at event " \o ToString(taken + 1) \o ": " \o ToString(Run[taken + 1]))
=============================================================================
