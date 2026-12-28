------------------------- MODULE LiveComebackRun --------------------------
(* Is a recorded run of the real supervisor and the real process a behaviour *)
(* of the model? Every line of the file named by RUN must be one action with *)
(* the recorded values. The gate reads the two messages of Judge: keep their *)
(* words.                                                                    *)
EXTENDS LiveComeback, Sequences, TLC, TLCExt, Json, IOUtils

Run == ndJsonDeserialize(IOEnv.RUN)
VARIABLE line
E == Run[line]
Is(name) == line <= Len(Run) /\ E.event = name

(* A process that leaves while the request says `running` was ended by a signal: it counts as a death. *)
Left(p) == IF wanted THEN Dies(p) ELSE Ends(p)

Logged ==
  \/ Is("world") /\ line = 1 /\ UNCHANGED vars
  \/ Is("server_up") /\ ServerStarts
  \/ Is("server_down") /\ ServerDies
  \/ Is("sees") /\ Sees
  \/ Is("count") /\ Count
  \/ Is("try") /\ Try
  \/ Is("noted") /\ NotesRunner
  \/ Is("spawn") /\ Spawn(Next1)
  \/ Is("named") /\ Name(Next1 - 1)
  \/ Is("end") /\ GivesUp
  \/ Is("lock") /\ TakesLock(E.process)
  \/ Is("ask") /\ Asks(E.process, E.good)
  \/ Is("look") /\ Looks(E.process, E.good)
  \/ Is("submit") /\ Sends(E.process)
  \/ Is("crash") /\ Dies(E.process)
  \/ Is("left") /\ Left(E.process)
  \/ Is("stop") /\ Stop

RunSpec == Init /\ line = 1 /\ [][Logged /\ line' = line + 1]_<<vars, line>>

Judge ==
  LET taken == TLCGet("stats").diameter - 1 IN
  IF taken = Len(Run) THEN PrintT("RUN ACCEPTED, events " \o ToString(taken))
  ELSE PrintT("RUN REFUSED at event " \o ToString(taken + 1) \o ": " \o ToString(Run[taken + 1]))
=============================================================================
