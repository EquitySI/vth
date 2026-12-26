------------------------------ MODULE FollowUps ------------------------------
(* The model of src/screens/chat/composerModel.ts: the follow-ups of one chat, *)
(* the PC that runs its turns, and another device that writes in the same chat. *)
(* One action is one thing that happens at once: the person presses something,  *)
(* an answer comes in, the PC takes a text or ends a turn, a connection drops.  *)
(* A read takes its answer on the PC when it is asked and brings it any time    *)
(* later, so everything can happen between the two.                             *)
EXTENDS Naturals, Sequences

CONSTANTS
  MaxTexts,     \* how many texts the person writes, a text sent again included
  MaxStops,     \* how often the person presses Stop
  MaxDrops,     \* how often a connection or a read breaks
  MaxOthers,    \* how many turns the other device starts
  MaxRestarts,  \* how often the app is closed and opened
  (* The protections. TRUE is the code; the gate switches each one off to see that a rule needs it. *)
  AskFirst,     \* settle: a text goes only on a read that says no turn runs
  NewestRead,   \* step "read": the answer of an older read does not count
  InOrder,      \* nextOf: the first of the list goes
  SetApart,     \* ended "unsure": a text that may have arrived does not go back into the list
  Hold,         \* step "stop" and ended: Stop and a failure pause the list
  PutBack,      \* ended "refused": a text the PC refused goes back into the list
  AskAgain      \* step "read": a PC that is busy is asked again

VARIABLES
  (* the app *)
  queue, held, picked, cur, unsure,
  ask,          \* no; idle or busy: the answer that is on its way; wait: the pause before the next read
  old,          \* the answer "idle" of a read that no longer counts is still on its way
  stopping,     \* the turn of cur was told to stop
  (* the request of cur *)
  way,          \* none, out (not at the PC yet), up (the PC has it), seen (and the app knows), done, failed, refused
  (* the PC *)
  own,          \* the text of this app whose turn runs; 0 when none
  other,        \* a turn of the other device runs
  took,         \* the texts the PC took
  (* what happened, for the rules; sent counts the requests that the PC did not refuse *)
  written, sent, gone, paused, raced, clash, stops, drops, others, restarts

app == <<queue, held, picked, cur, unsure, ask, old, stopping>>
vars == <<app, way, own, other, took, written, sent, gone, paused, raced, clash, stops, drops, others, restarts>>

Texts == 1..MaxTexts
Range(s) == {s[k] : k \in 1..Len(s)}
Without(s, i) == SelectSeq(s, LAMBDA x : x # i)

Init ==
  /\ queue = <<>> /\ held = FALSE /\ picked = 0 /\ cur = 0 /\ unsure = {}
  /\ ask = "no" /\ old = FALSE /\ stopping = FALSE
  /\ way = "none" /\ own = 0 /\ other = FALSE /\ took = {}
  /\ written = 0 /\ sent = [i \in Texts |-> 0] /\ gone = {}
  /\ paused = FALSE /\ raced = FALSE /\ clash = FALSE
  /\ stops = 0 /\ drops = 0 /\ others = 0 /\ restarts = 0

Look == IF own # 0 \/ other THEN "busy" ELSE "idle"

(* composerModel.ts:settle. The app after a step: its list, hold, pick and the text on its way. *)
Settle(q, h, p, c) ==
  LET empty == q = <<>>
      wants == c = 0 /\ ~empty /\ (p # 0 \/ ~h)
      asks == wants /\ ask = "no"
  IN /\ queue' = q
     /\ held' = (h /\ ~empty)
     /\ picked' = IF empty THEN 0 ELSE p
     /\ cur' = c
     /\ ask' = IF ~wants THEN "no" ELSE IF asks THEN Look ELSE ask
     /\ old' = (old \/ (~wants /\ ask = "idle"))
     /\ raced' = IF asks THEN FALSE ELSE raced

Paused(q, p) == paused' = (p /\ q # <<>>)

(* composerModel.ts:put, for a text that is written *)
Write ==
  /\ written < MaxTexts
  /\ written' = written + 1
  /\ LET i == written + 1
         q == Append(queue, i)
         atOnce == held /\ cur = 0 /\ picked = 0
     IN Settle(q, held, IF atOnce THEN i ELSE picked, cur) /\ Paused(q, paused)
  /\ UNCHANGED <<unsure, stopping, way, own, other, took, sent, gone, clash, stops, drops, others, restarts>>

(* composerModel.ts:put, for a text the person sends again: a new text, before the others *)
Retry(i) ==
  /\ i \in unsure /\ written < MaxTexts
  /\ written' = written + 1
  /\ unsure' = unsure \ {i}
  /\ gone' = gone \cup {i}
  /\ LET j == written + 1
         q == <<j>> \o queue
         atOnce == held /\ cur = 0 /\ picked = 0
     IN Settle(q, held, IF atOnce THEN j ELSE picked, cur) /\ Paused(q, paused)
  /\ UNCHANGED <<stopping, way, own, other, took, sent, clash, stops, drops, others, restarts>>

Remove(i) ==
  /\ i \in Range(queue)
  /\ gone' = gone \cup {i}
  /\ LET q == Without(queue, i) IN Settle(q, held, IF picked = i THEN 0 ELSE picked, cur) /\ Paused(q, paused)
  /\ UNCHANGED <<unsure, stopping, way, own, other, took, written, sent, clash, stops, drops, others, restarts>>

SendNow(i) ==
  /\ i \in Range(queue)
  /\ Settle(queue, FALSE, i, cur) /\ paused' = FALSE
  /\ stopping' = (stopping \/ cur # 0)
  /\ UNCHANGED <<unsure, way, own, other, took, written, sent, gone, clash, stops, drops, others, restarts>>

Resume ==
  /\ held
  /\ Settle(queue, FALSE, picked, cur) /\ paused' = FALSE
  /\ UNCHANGED <<unsure, stopping, way, own, other, took, written, sent, gone, clash, stops, drops, others, restarts>>

Stop ==
  /\ stops < MaxStops
  /\ stops' = stops + 1
  /\ Settle(queue, IF Hold THEN TRUE ELSE held, 0, cur) /\ Paused(queue, TRUE)
  /\ stopping' = (stopping \/ cur # 0)
  /\ UNCHANGED <<unsure, way, own, other, took, written, sent, gone, clash, drops, others, restarts>>

(* composerModel.ts:step "read", no turn runs: the text goes. *)
Goes(i) ==
  /\ queue' = Without(queue, i)
  /\ cur' = i /\ picked' = 0 /\ ask' = "no" /\ stopping' = FALSE
  /\ held' = (held /\ Without(queue, i) # <<>>)
  /\ paused' = (paused /\ Without(queue, i) # <<>>)
  /\ way' = "out"
  /\ sent' = [sent EXCEPT ![i] = @ + 1]

Next1 == IF picked # 0 THEN {picked} ELSE IF InOrder THEN {queue[1]} ELSE Range(queue)

Answer ==
  /\ ask = "idle" \/ (~AskFirst /\ ask \in {"busy", "wait"})
  /\ \E i \in Next1 : Goes(i)
  /\ UNCHANGED <<unsure, old, own, other, took, written, gone, raced, clash, stops, drops, others, restarts>>

AnswerBusy ==
  /\ ask = "busy"
  /\ ask' = "wait"
  /\ UNCHANGED <<queue, held, picked, cur, unsure, old, stopping, way, own, other, took, written, sent, gone, paused, raced, clash, stops, drops, others, restarts>>

(* The read broke: nobody knows, so the app asks again. *)
AnswerLost ==
  /\ ask \in {"idle", "busy"} /\ drops < MaxDrops
  /\ drops' = drops + 1
  /\ ask' = "wait"
  /\ UNCHANGED <<queue, held, picked, cur, unsure, old, stopping, way, own, other, took, written, sent, gone, paused, raced, clash, stops, others, restarts>>

Again ==
  /\ AskAgain /\ ask = "wait"
  /\ ask' = Look /\ raced' = FALSE
  /\ UNCHANGED <<queue, held, picked, cur, unsure, old, stopping, way, own, other, took, written, sent, gone, paused, clash, stops, drops, others, restarts>>

(* The answer "no turn runs" of a read that no longer counts comes in. *)
OldAnswer ==
  /\ old
  /\ old' \in BOOLEAN  \* another one may still be on its way
  /\ IF NewestRead \/ ask = "no"
       THEN UNCHANGED <<queue, held, picked, cur, ask, stopping, paused, way, sent>>
       ELSE \E i \in Next1 : Goes(i)
  /\ UNCHANGED <<unsure, own, other, took, written, gone, raced, clash, stops, drops, others, restarts>>

(* ---- the PC ---- *)

Take ==
  /\ way = "out"
  /\ way' = "up" /\ own' = cur /\ took' = took \cup {cur}
  /\ clash' = (clash \/ own # 0 \/ (other /\ ~raced))
  /\ UNCHANGED <<app, other, written, sent, gone, paused, raced, stops, drops, others, restarts>>

Refuse ==
  /\ way = "out" /\ drops < MaxDrops
  /\ drops' = drops + 1
  /\ way' = "refused"
  /\ sent' = [sent EXCEPT ![cur] = 0]
  /\ UNCHANGED <<app, own, other, took, written, gone, paused, raced, clash, stops, others, restarts>>

(* The event `start` with the session comes in: the app knows that the PC has the text. *)
Started ==
  /\ way = "up"
  /\ way' = "seen"
  /\ UNCHANGED <<app, own, other, took, written, sent, gone, paused, raced, clash, stops, drops, others, restarts>>

TurnOver(how) ==
  /\ own # 0
  /\ own' = 0
  /\ way' = IF own = cur /\ way \in {"up", "seen"} THEN how ELSE way
  /\ UNCHANGED <<app, other, took, written, sent, gone, paused, raced, clash, stops, drops, others, restarts>>

OtherStarts ==
  /\ ~other /\ others < MaxOthers
  /\ others' = others + 1
  /\ other' = TRUE
  /\ raced' = (ask = "idle" \/ way = "out")
  /\ UNCHANGED <<app, way, own, took, written, sent, gone, paused, clash, stops, drops, restarts>>

OtherOver ==
  /\ other
  /\ other' = FALSE
  /\ raced' = FALSE
  /\ UNCHANGED <<app, way, own, took, written, sent, gone, paused, clash, stops, drops, others, restarts>>

(* ---- composerModel.ts:ended ---- *)

Ended(end) ==
  LET back == (end = "refused" /\ PutBack) \/ (end = "unsure" /\ ~SetApart)
      q == IF back THEN <<cur>> \o queue ELSE queue
      bad == end \notin {"done", "lost"}
      h == held \/ (Hold /\ bad /\ picked = 0)
  IN /\ Settle(q, h, picked, 0)
     /\ Paused(q, paused \/ (bad /\ picked = 0))
     /\ unsure' = IF end = "unsure" /\ SetApart THEN unsure \cup {cur} ELSE unsure
     /\ way' = "none" /\ stopping' = FALSE
     /\ UNCHANGED <<own, other, took, written, sent, gone, clash, stops, others, restarts>>

End ==
  /\ way \in {"done", "failed", "refused"}
  /\ Ended(way)
  /\ UNCHANGED drops

(* The connection is gone and re-attaching did not help. A turn that runs goes on at the PC. *)
Drop ==
  /\ cur # 0 /\ drops < MaxDrops
  /\ drops' = drops + 1
  /\ Ended(IF way = "seen" THEN "lost" ELSE "unsure")

(* Stop ends the turn for the app at once; the PC may need a moment, or may not hear of it. *)
Stopped ==
  /\ cur # 0 /\ stopping
  /\ Ended(IF way = "seen" THEN "stopped" ELSE "unsure")
  /\ UNCHANGED drops

(* The app is closed and opened again: the list was in its memory. *)
Restart ==
  /\ restarts < MaxRestarts
  /\ restarts' = restarts + 1
  /\ gone' = gone \cup Range(queue) \cup unsure \cup (IF cur = 0 THEN {} ELSE {cur})
  /\ queue' = <<>> /\ held' = FALSE /\ picked' = 0 /\ cur' = 0 /\ unsure' = {}
  /\ ask' = "no" /\ old' = FALSE /\ stopping' = FALSE /\ paused' = FALSE
  /\ way' = "none"
  /\ UNCHANGED <<own, other, took, written, sent, raced, clash, stops, drops, others>>

Next ==
  \/ Write \/ Resume \/ Stop
  \/ \E i \in Texts : Retry(i)
  \/ \E i \in Texts : Remove(i)
  \/ \E i \in Texts : SendNow(i)
  \/ Answer \/ AnswerBusy \/ AnswerLost \/ Again \/ OldAnswer
  \/ Take \/ Refuse \/ Started
  \/ \E how \in {"done", "failed"} : TurnOver(how)
  \/ OtherStarts \/ OtherOver
  \/ End \/ Drop \/ Stopped \/ Restart

(* What must happen sooner or later: answers come, turns end. Nobody has to press anything. *)
Fair ==
  /\ WF_vars(Answer) /\ WF_vars(AnswerBusy) /\ WF_vars(Again)
  /\ WF_vars(Take) /\ WF_vars(\E how \in {"done", "failed"} : TurnOver(how)) /\ WF_vars(OtherOver)
  /\ WF_vars(End)

Spec == Init /\ [][Next]_vars /\ Fair
=============================================================================
