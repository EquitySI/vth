---------------------------- MODULE FollowUpsRun ----------------------------
(* Is a recorded run of the real composerModel.ts a behaviour of the model?  *)
(* Every line of the file named by RUN must be one action, and leave the app *)
(* and the PC as recorded. The gate reads the two messages of Judge: keep    *)
(* their words.                                                              *)
EXTENDS FollowUpsRules, TLC, TLCExt, Json, IOUtils

Run == ndJsonDeserialize(IOEnv.RUN)
VARIABLE line
E == Run[line]
Is(name) == line <= Len(Run) /\ E.event = name

After ==
  /\ queue' = E.queue /\ held' = E.held /\ picked' = E.picked /\ cur' = E.cur
  /\ unsure' = Range(E.unsure) /\ ask' = E.ask
  /\ way' = E.way /\ own' = E.own /\ other' = E.other

Logged ==
  \/ Is("write") /\ Write
  \/ Is("retry") /\ Retry(E.item)
  \/ Is("remove") /\ Remove(E.item)
  \/ Is("sendNow") /\ SendNow(E.item)
  \/ Is("resume") /\ Resume
  \/ Is("stop") /\ Stop
  \/ Is("restart") /\ Restart
  \/ Is("answer") /\ (Answer \/ AnswerBusy)
  \/ Is("answerLost") /\ AnswerLost
  \/ Is("again") /\ Again
  \/ Is("oldAnswer") /\ OldAnswer
  \/ Is("take") /\ Take
  \/ Is("refuse") /\ Refuse
  \/ Is("started") /\ Started
  \/ Is("over") /\ TurnOver(E.how)
  \/ Is("otherStarts") /\ OtherStarts
  \/ Is("otherOver") /\ OtherOver
  \/ Is("end") /\ End
  \/ Is("drop") /\ Drop
  \/ Is("stopped") /\ Stopped

RunSpec == Init /\ line = 1 /\ [][Logged /\ After /\ line' = line + 1]_<<vars, line>>

Judge ==
  LET taken == TLCGet("stats").diameter - 1 IN
  IF taken = Len(Run) THEN PrintT("RUN ACCEPTED, events " \o ToString(taken))
  ELSE PrintT("RUN REFUSED at event " \o ToString(taken + 1) \o ": " \o ToString(Run[taken + 1]))
=============================================================================
