---------------------------- MODULE LiveSession ----------------------------
(* The model of services/live_session.py and live_wait.py: a process that     *)
(* claims a bar on disk, hands its orders to the connector service one by one *)
(* and settles what has no answer before it goes on. One action is one write  *)
(* of a file or one request, so the process can die between any two of them   *)
(* and be started again. Time is not counted: a bar may close at any moment.  *)
(* The sign-in, the feed and the age of a bar are not part of it.             *)
EXTENDS Integers, FiniteSets

CONSTANTS
  Bars,         \* bars that close; the bar 0 is there at the first start
  N,            \* orders of each bar
  MaxBad,       \* how many bad things may happen: a death, a refusal, a request without an answer
  (* The protections. TRUE is the code; a rule must break when its own are off. *)
  SettleFirst,  \* Waiting.ready: no bar is claimed while an order has no known result
  DropRest,     \* live.run_live: after an order that failed the bar sends nothing more
  ClaimFirst,   \* _Runner._bar: the claim is on disk before the decision, and read at every start
  LookSent,     \* _Runner._handed_over: a bar with a line in the send journal is left out
  History       \* _Runner._prepare: a bar that is there at a start is never decided

VARIABLES
  (* files *)
  claimed,      \* the last bar in the state file
  shown,        \* what the state file says of it: none, deciding, done, failed, unsettled, skipped
  reserved,     \* order -> it has a line in the send journal
  answer,       \* order -> what the order audit holds: none, acked, rejected, error
  settled,      \* order -> the session journal holds its settled line
  (* the venue and the dataset *)
  sent,         \* order -> how often it was handed to the venue
  newest,       \* the newest bar of the dataset
  bad,          \* bad things so far
  (* the process *)
  at,           \* where it is: off, idle, ready, claimed, deciding, reserved, sent, over
  bar,          \* the bar it is at
  next,         \* the next order of that bar
  hist          \* the newest bar at its start: that one and all before it are history

disk == <<claimed, shown, reserved, answer, settled>>
process == <<bar, next, hist>>
vars == <<disk, sent, newest, bad, at, process>>

Orders == (1..Bars) \X (1..N)
Bad == bad < MaxBad /\ bad' = bad + 1
Known(o) == ~reserved[o] \/ answer[o] \in {"acked", "rejected"} \/ settled[o]
Open == \E o \in Orders : ~Known(o)
This == <<bar, next>>

Init ==
  /\ claimed = 0 /\ shown = "none" /\ newest = 0 /\ bad = 0
  /\ reserved = [o \in Orders |-> FALSE] /\ settled = [o \in Orders |-> FALSE]
  /\ answer = [o \in Orders |-> "none"] /\ sent = [o \in Orders |-> 0]
  /\ at = "off" /\ bar = 0 /\ next = 1 /\ hist = 0

BarCloses ==
  /\ newest < Bars /\ newest' = newest + 1
  /\ UNCHANGED <<disk, sent, bad, at, process>>

(* start: a person's, or a comeback. Every bar that exists now is history. *)
Start ==
  /\ at = "off" /\ at' = "idle" /\ hist' = newest /\ bar' = 0 /\ next' = 1
  /\ UNCHANGED <<disk, sent, newest, bad>>

(* Waiting._settle: one settled line. The venue is asked by reading only, which changes nothing here. *)
Settle(o) ==
  /\ at = "idle" /\ ~Known(o)
  /\ settled' = [settled EXCEPT ![o] = TRUE]
  /\ UNCHANGED <<claimed, shown, reserved, answer, sent, newest, bad, at, process>>

(* Waiting.ready: a bar that was cut off is written as failed once its orders are known. *)
Mark ==
  /\ at \in {"idle", "ready"} /\ ~Open /\ shown \in {"deciding", "unsettled"}
  /\ shown' = "failed"
  /\ UNCHANGED <<claimed, reserved, answer, settled, sent, newest, bad, at, process>>

Handed(b) == \E n \in 1..N : reserved[<<b, n>>]
New(b) == /\ History => b > hist
          /\ ClaimFirst => b > claimed
          /\ LookSent => ~Handed(b)

(* _Runner._skip: a newer bar is there, or another reason that is not part of the model. It sends *)
(* nothing. *)
Skip(b) ==
  /\ \/ at = "idle" /\ b \in 1..newest /\ New(b)
     \/ at = "ready" /\ b = bar
  /\ at' = "idle" /\ claimed' = b /\ shown' = "skipped"
  /\ UNCHANGED <<reserved, answer, settled, sent, newest, bad, process>>

(* Waiting._reach: the account is read before a bar is claimed. A failed read is repeated, and *)
(* another bar may close meanwhile. *)
Read(b) ==
  /\ at = "idle" /\ b <= newest /\ New(b) /\ (SettleFirst => ~Open)
  /\ at' = "ready" /\ bar' = b /\ next' = 1
  /\ UNCHANGED <<disk, sent, newest, bad, hist>>

ReadFails ==
  /\ at = "idle" /\ New(newest) /\ (SettleFirst => ~Open) /\ Bad
  /\ UNCHANGED <<disk, sent, newest, at, process>>

(* The state file says `deciding`: from here on the bar is never decided again. *)
Claim ==
  /\ at = "ready" /\ bar = newest /\ New(bar)
  /\ at' = "claimed"
  /\ claimed' = (IF ClaimFirst THEN bar ELSE claimed) /\ shown' = "deciding"
  /\ UNCHANGED <<reserved, answer, settled, sent, newest, bad, process>>

(* live.run_live reads the account once. *)
Decide ==
  /\ at = "claimed" /\ at' = "deciding"
  /\ UNCHANGED <<disk, sent, newest, bad, process>>

DecideFails ==
  /\ at = "claimed" /\ at' = "over" /\ Bad
  /\ UNCHANGED <<disk, sent, newest, process>>

(* ConnectorService.submit: the line of the send journal, then the request. *)
Reserve ==
  /\ at = "deciding" /\ next <= N /\ at' = "reserved"
  /\ reserved' = [reserved EXCEPT ![This] = TRUE]
  /\ UNCHANGED <<claimed, shown, answer, settled, sent, newest, bad, process>>

Send ==
  /\ at = "reserved" /\ at' = "sent"
  /\ sent' = [sent EXCEPT ![This] = IF @ < 2 THEN @ + 1 ELSE @]   \* a third time is no worse
  /\ UNCHANGED <<disk, newest, bad, process>>

(* The row of the order audit. An answer that is an error leaves it open what became of the order. *)
Acked ==
  /\ at = "sent" /\ at' = "deciding" /\ next' = next + 1
  /\ answer' = [answer EXCEPT ![This] = "acked"]
  /\ UNCHANGED <<claimed, shown, reserved, settled, sent, newest, bad, bar, hist>>

Refused(said) ==
  /\ at = "sent" /\ Bad
  /\ answer' = [answer EXCEPT ![This] = said]
  /\ IF DropRest THEN at' = "over" /\ next' = next ELSE at' = "deciding" /\ next' = next + 1
  /\ UNCHANGED <<claimed, shown, reserved, settled, sent, newest, bar, hist>>

(* _Runner._report and _goes_on: the bar is over, and the state file says how. *)
Done ==
  /\ at = "deciding" /\ next > N /\ ~Open
  /\ at' = "idle" /\ shown' = "done"
  /\ UNCHANGED <<claimed, reserved, answer, settled, sent, newest, bad, process>>

Failed ==
  /\ \/ at = "over" /\ bad' = bad
     \/ at \in {"claimed", "deciding", "reserved", "sent"} /\ Bad   \* over its time: it is left
  /\ at' = "idle" /\ shown' = (IF Open THEN "unsettled" ELSE "failed")
  /\ UNCHANGED <<claimed, reserved, answer, settled, sent, newest, process>>

Stop ==
  /\ at = "idle" /\ at' = "off"
  /\ UNCHANGED <<disk, sent, newest, bad, process>>

Crash ==
  /\ at # "off" /\ at' = "off" /\ Bad
  /\ UNCHANGED <<disk, sent, newest, process>>

Next ==
  \/ BarCloses \/ Start \/ Mark \/ ReadFails \/ Claim \/ Decide \/ DecideFails
  \/ Reserve \/ Send \/ Acked \/ Done \/ Failed \/ Stop \/ Crash
  \/ \E o \in Orders : Settle(o)
  \/ \E b \in 1..Bars : Skip(b) \/ Read(b)
  \/ \E said \in {"rejected", "error"} : Refused(said)

(* A healthy process goes on. Nobody has to start one that died, and nothing bad has to happen. *)
Healthy ==
  \/ Mark \/ Claim \/ Decide \/ Reserve \/ Send \/ Acked \/ Done \/ Failed
  \/ \E o \in Orders : Settle(o)
  \/ \E b \in 1..Bars : Skip(b) \/ Read(b)

Spec == Init /\ [][Next]_vars /\ WF_vars(Healthy)

(* ---- What a session promises: LIV-R10 and LIV-R14 of logic.json, from Spec 33 section 14.9 ---- *)

(* LIV-R10: no bar is decided, and no new order is begun, while an order of the runner has no known *)
(* result. *)
LIV_R10_FIRST_THE_ANSWERS ==
  [][/\ at' = "claimed" /\ at # "claimed" => ~Open
     /\ (\E o \in Orders : reserved'[o] /\ ~reserved[o]) => ~Open]_vars

(* LIV-R10, the other half: an order without a known result gets one, or the process is gone. *)
LIV_R10_SETTLES == [](Open => <>(~Open \/ at = "off"))

(* LIV-R14: an id is handed to the venue at most once, over every wait, crash and comeback. *)
LIV_R14_ONCE == \A o \in Orders : sent[o] <= 1

(* LIV-R14: after a comeback no order of an earlier bar goes out: each send is of the bar that this *)
(* process claimed, and that bar closed after its start. *)
LIV_R14_OF_THIS_BAR ==
  [][\A o \in Orders : sent'[o] > sent[o] => o[1] = bar /\ bar > hist /\ at = "reserved"]_vars
=============================================================================
