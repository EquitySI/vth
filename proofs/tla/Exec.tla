-------------------------------- MODULE Exec --------------------------------
(* The model of services/execution/runtime.py: a process that writes its plan, *)
(* hands each child to the connector service and writes a journal row after    *)
(* each answer. One action is one row on disk or one call through a port, so   *)
(* the process can die between any two of them and be started again. The       *)
(* service and the algorithm may answer anything. Time is not counted: the     *)
(* window may end at any moment.                                               *)
EXTENDS Naturals

CONSTANTS
  N,            \* slices of the plan
  MaxBad,       \* how many bad things may happen: a death, a refusal, an error, a halt
  (* The protections. TRUE is the code; a rule must break when its own is off. *)
  PlanFirst,    \* run: the plan row is on disk before the first child is sent
  CheckPlan,    \* ExecJournal.read and plan: another content or a torn line is refused
  SameId,       \* _child_id: a rerun sends a child under the id it had
  HaltStops,    \* _stop: after CONNECTOR_HALTED nothing is written, cancels included
  ErrorStops,   \* _stop: after a venue error nothing is sent
  Skips,        \* _live: a cap refusal skips the slice: no second try, and the run goes on
  KeepQty,      \* _check_child: a skipped quantity is not added to the next child
  Final,        \* _live: a finished run ends
  ReadAgain     \* _live: the clock is read again after the last wait, directly before the submit

VARIABLES
  disk,         \* the content of the plan row on disk, or "none"
  torn,         \* the last line of the journal is half a line
  known,        \* child -> what the send journal of the service says: new, acked, unknown
  orders,       \* child -> its orders at the venue
  units,        \* child -> its quantity at the venue, in planned quantities
  filled,       \* child -> it is filled
  gone,         \* child -> it was cancelled at the venue
  halt,         \* the account is halted
  over,         \* the window has ended
  bad,          \* bad things so far
  byPlan,       \* the plan fixes the price of each child (market, limit, twap, vwap); else the touch does
  (* the process *)
  want,         \* the content it was started with
  at,           \* where it is: off, reading, planned, late_plan, deciding, pricing, due, handed,
                \* answered, stopping, refused, closing
  state,        \* of the last attempt that began: none, PLANNED, RUNNING, DONE, EXPIRED, STOPPED
  next,         \* the next slice
  asked,        \* child -> how often this attempt handed it to the service
  cancels,      \* child -> how often this attempt asked to cancel it
  own,          \* child -> this attempt sent it and has not cancelled it
  answer,       \* the last answer of the service to this attempt
  look,         \* what the last read of the halt file said: no, clear, halted
  owed,         \* a cancel was answered and its row is not written yet
  carry         \* quantity skipped so far, when KeepQty is off

journal == <<disk, torn>>
venue == <<known, orders, units, filled, gone>>
world == <<halt, over, byPlan>>
run == <<want, state, next, asked, cancels, own, answer, look, owed, carry>>
vars == <<journal, venue, world, bad, at, run>>

Slices == 0..(N - 1)
Zero == [i \in Slices |-> 0]
None == [i \in Slices |-> FALSE]
Bad == bad < MaxBad /\ bad' = bad + 1

Init ==
  /\ disk = "none" /\ torn = FALSE
  /\ known = [i \in Slices |-> "new"]
  /\ orders = Zero /\ units = Zero /\ filled = None /\ gone = None
  /\ halt = FALSE /\ over = FALSE /\ bad = 0 /\ byPlan \in BOOLEAN
  /\ want = "a" /\ at = "off" /\ state = "none" /\ next = 0
  /\ asked = Zero /\ cancels = Zero /\ own = None
  /\ answer = "none" /\ look = "no" /\ owed = FALSE /\ carry = 0

(* ExecutionRuntime.run, for the parent "a" or, by mistake, under the same id for "b". *)
Start(c) ==
  /\ at = "off" /\ at' = "reading" /\ want' = c
  /\ IF c = "a" THEN bad' = bad ELSE Bad
  /\ UNCHANGED <<journal, venue, world, state, next, asked, cancels, own, answer, look, owed, carry>>

Readable == CheckPlan => (~torn /\ disk \in {"none", want})

(* EXEC_PARENT_CONFLICT: another content, or a torn line. *)
Conflict ==
  /\ at = "reading" /\ ~Readable
  /\ at' = "off"
  /\ UNCHANGED <<journal, venue, world, bad, run>>

(* The row `plan`. *)
PlanRow ==
  /\ at = (IF PlanFirst THEN "reading" ELSE "late_plan") /\ Readable /\ disk = "none"
  /\ disk' = want
  /\ at' = (IF PlanFirst THEN "planned" ELSE "deciding")
  /\ UNCHANGED <<torn, venue, world, bad, run>>

(* The row `run_started`: a new attempt. *)
Begin ==
  /\ \/ at = "planned"
     \/ at = "reading" /\ Readable /\ (disk # "none" \/ ~PlanFirst)
  /\ at' = "deciding" /\ state' = "PLANNED" /\ next' = 0
  /\ asked' = Zero /\ cancels' = Zero /\ own' = None
  /\ answer' = "none" /\ look' = "no" /\ owed' = FALSE /\ carry' = 0
  /\ UNCHANGED <<journal, venue, world, bad, want>>

(* MarketSource.snapshot, right after the clock was read. The window may end from here on: while *)
(* the market data, the algorithm or the cancel of an earlier child takes its time.              *)
Snapshot ==
  /\ at = "deciding" /\ (next < N => ~over)
  /\ at' = "pricing"
  /\ UNCHANGED <<journal, venue, world, bad, run>>

(* ExecutionAlgo.decide answers Send, Wait, Finish, Refuse, or something that is refused. *)
Send ==
  /\ at = "pricing" /\ next < N
  /\ at' = "due"
  /\ UNCHANGED <<journal, venue, world, bad, run>>

Wait ==
  /\ at = "pricing" /\ at' = "deciding"
  /\ UNCHANGED <<journal, venue, world, bad, run>>

Finished ==
  /\ \/ at = "pricing" /\ next = N /\ bad' = bad
     \/ at = "pricing" /\ next < N /\ Bad
     \/ at = "answered" /\ answer = "halted" /\ ~HaltStops /\ bad' = bad
     \/ at = "off" /\ state = "STOPPED" /\ ~Final /\ bad' = bad
  /\ at' = "closing"
  /\ UNCHANGED <<journal, venue, world, run>>

Refuse ==
  /\ at = "pricing" /\ Bad /\ at' = "stopping"
  /\ UNCHANGED <<journal, venue, world, run>>

Deviate ==
  /\ at = "pricing" /\ Bad /\ at' = "refused"
  /\ UNCHANGED <<journal, venue, world, run>>

(* The sending phase is over: the algorithm has finished, or the window has. The clock says so at *)
(* the top of the loop, or when it is read again before the submit: that child is held back.      *)
Closing ==
  \/ at = "closing"
  \/ at = "deciding" /\ next < N /\ over
  \/ at = "due" /\ over /\ ReadAgain

(* ConnectorService.halted, read by _cancel_own before it cancels: before the next slice, or at *)
(* the end. Where the window ends in between, it is read for both.                              *)
Look ==
  /\ at = "due" \/ (Closing /\ over)
  /\ ~owed /\ answer \notin {"error", "halted"}
  /\ look' = (IF halt THEN "halted" ELSE "clear")
  /\ at' \in (IF at = "due" THEN {at} ELSE {}) \cup (IF Closing THEN {"closing"} ELSE {})
  /\ UNCHANGED <<journal, venue, world, bad, want, state, next, asked, cancels, own, answer, owed, carry>>

Rests(i) == orders[i] > 0 /\ ~filled[i] /\ ~gone[i]

(* ConnectorService.cancel for a child of this attempt: before the next slice, or at the end.     *)
(* ORDER_UNKNOWN says that no such order rests, as after a fill in between: the run goes on.      *)
Cancel(i) ==
  /\ \/ at \in {"due", "closing"} /\ look = "clear" /\ ~owed
     \/ at = "closing" /\ (~HaltStops \/ ~Final)
  /\ own[i]
  /\ cancels' = [cancels EXCEPT ![i] = @ + 1]
  /\ \/ /\ Rests(i) /\ gone' = [gone EXCEPT ![i] = TRUE] /\ own' = [own EXCEPT ![i] = FALSE]
        /\ answer' = "cancelled" /\ owed' = TRUE /\ at' = at /\ bad' = bad
     \/ /\ gone' = gone /\ own' = [own EXCEPT ![i] = FALSE]
        /\ answer' = "not open" /\ owed' = owed /\ at' = at
        /\ IF Rests(i) THEN Bad ELSE bad' = bad
     \/ /\ gone' = gone /\ own' = own /\ Bad
        /\ answer' \in {"error", "halted"} /\ owed' = owed /\ at' = "answered"
  /\ UNCHANGED <<journal, known, orders, units, filled, world, want, state, next, asked, look, carry>>

(* The row `cancel_sent`. *)
CancelRow ==
  /\ owed /\ at \in {"due", "closing"} /\ owed' = FALSE
  /\ UNCHANGED <<journal, venue, world, bad, at, want, state, next, asked, cancels, own, answer, look, carry>>

(* The clock is read and the child is handed to ConnectorService.submit. Nothing is waited for     *)
(* between the two, so they are one step. The window may still end while the service works.        *)
HandOver ==
  /\ at = "due" /\ ~owed /\ (ReadAgain => ~over)
  /\ at' = "handed"
  /\ UNCHANGED <<journal, venue, world, bad, run>>

(* What ConnectorService.submit does and answers, one action for each kind of answer. *)
MayAsk == at = "handed"

Asked(what) ==
  /\ asked' = [asked EXCEPT ![next] = @ + 1]
  /\ own' = [own EXCEPT ![next] = what \in {"sent", "duplicate"}]
  /\ answer' = what /\ state' = "RUNNING" /\ look' = "no"
  /\ at' = "answered"
  /\ UNCHANGED <<journal, filled, gone, over, byPlan, want, next, cancels, owed>>

Placed ==
  /\ orders' = [orders EXCEPT ![next] = @ + 1]
  /\ units' = [units EXCEPT ![next] = @ + 1 + carry]

Free == known[next] = "new" \/ ~SameId

Sent ==
  /\ MayAsk /\ ~halt /\ Free
  /\ Placed /\ known' = [known EXCEPT ![next] = "acked"]
  /\ Asked("sent") /\ UNCHANGED <<halt, bad, carry>>

Duplicate ==
  /\ MayAsk /\ ~halt /\ ~Free /\ known[next] = "acked"
  /\ Asked("duplicate") /\ UNCHANGED <<known, orders, units, halt, bad, carry>>

(* ORDER_DUPLICATE: the touch has moved, so the child has another price under its old id. *)
OtherPrice ==
  /\ MayAsk /\ ~halt /\ ~Free /\ ~byPlan
  /\ Asked("other") /\ UNCHANGED <<known, orders, units, halt, bad, carry>>

CapRefusal ==
  /\ MayAsk /\ ~halt /\ Bad
  /\ carry' = (IF KeepQty THEN carry ELSE carry + 1)
  /\ Asked("cap") /\ UNCHANGED <<known, orders, units, halt>>

(* A venue error. The order may be there or not, and the service may know which or not. An id of  *)
(* which nobody knows whether it was sent is ORDER_UNKNOWN for ever.                               *)
VenueError ==
  /\ MayAsk /\ ~halt
  /\ \/ UNCHANGED <<known, orders, units>> /\ (IF known[next] = "unknown" THEN bad' = bad ELSE Bad)
     \/ Free /\ Bad /\ known' = [known EXCEPT ![next] = "unknown"] /\ UNCHANGED <<orders, units>>
     \/ Free /\ Bad /\ known' = [known EXCEPT ![next] = "unknown"] /\ Placed
  /\ Asked("error") /\ UNCHANGED <<halt, carry>>

Halted ==
  /\ MayAsk /\ halt
  /\ Asked("halted") /\ UNCHANGED <<known, orders, units, halt, bad, carry>>

(* A read of the service or of the market fails: snapshot, open_orders, fills. *)
ReadFails ==
  /\ at \in {"deciding", "pricing", "due", "closing"} /\ ~owed /\ Bad
  /\ answer' \in {"error", "halted"} /\ at' = "answered"
  /\ UNCHANGED <<journal, venue, world, want, state, next, asked, cancels, own, look, owed, carry>>

(* The row after an answer: slice_sent, slice_duplicate, slice_skipped. *)
Row ==
  /\ at = "answered"
  /\ \/ answer \in {"sent", "duplicate", "cap"}
     \/ answer = "error" /\ ~ErrorStops /\ next < N
  /\ next' \in {next + 1} \cup (IF answer = "cap" /\ ~Skips THEN {next} ELSE {})
  /\ at' = (IF ~PlanFirst /\ disk = "none" THEN "late_plan" ELSE "deciding")
  /\ UNCHANGED <<journal, venue, world, bad, want, state, asked, cancels, own, answer, look, owed, carry>>

(* The row `slice_failed`. *)
FailedRow ==
  /\ at = "answered" /\ answer = "error" /\ next < N
  /\ at' = "stopping"
  /\ UNCHANGED <<journal, venue, world, bad, run>>

(* The row `run_stopped`: after a halt, an error or a refusal of the algorithm. *)
Stop ==
  /\ \/ at = "stopping"
     \/ at = "answered" /\ answer \in {"halted", "other"}
     \/ at = "answered" /\ answer = "error" /\ next = N
     \/ at = "answered" /\ answer = "cap" /\ ~Skips
  /\ state' = "STOPPED" /\ at' = "off"
  /\ UNCHANGED <<journal, venue, world, bad, want, next, asked, cancels, own, answer, look, owed, carry>>

(* The rows `run_done` and `run_expired`. Before them each child of this attempt that rests was  *)
(* cancelled, unless the halt file was there. Only the children of this attempt count.            *)
Finish ==
  /\ Closing /\ ~owed /\ answer \notin {"error", "halted"}
  /\ (at = "closing" /\ look = "halted") \/ \A i \in Slices : ~(own[i] /\ Rests(i))
  /\ state' = (IF \A i \in Slices : asked[i] > 0 /\ filled[i] THEN "DONE" ELSE "EXPIRED")
  /\ at' = "off"
  /\ UNCHANGED <<journal, venue, world, bad, want, next, asked, cancels, own, answer, look, owed, carry>>

(* An error that is no answer of the service, such as a call that is cancelled, ends the process  *)
(* without a last row.                                                                             *)
Raise ==
  /\ at # "off" /\ (IF at = "refused" THEN bad' = bad ELSE Bad)
  /\ at' = "off"
  /\ UNCHANGED <<journal, venue, world, run>>

(* The process dies, between two steps or in the middle of a row. *)
Crash ==
  /\ at # "off" /\ Bad
  /\ at' = "off" /\ torn' \in {torn, TRUE}
  /\ UNCHANGED <<disk, venue, world, run>>

Fill(i) ==
  /\ Rests(i) /\ filled' = [filled EXCEPT ![i] = TRUE]
  /\ UNCHANGED <<journal, known, orders, units, gone, world, bad, at, run>>

(* A person halts the account, or lifts the halt. *)
Halt ==
  /\ ~halt /\ Bad /\ halt' = TRUE
  /\ UNCHANGED <<journal, venue, over, byPlan, at, run>>

Resume ==
  /\ halt /\ halt' = FALSE
  /\ UNCHANGED <<journal, venue, over, byPlan, bad, at, run>>

WindowEnds ==
  /\ ~over /\ over' = TRUE
  /\ UNCHANGED <<journal, venue, halt, byPlan, bad, at, run>>

Next ==
  \/ \E c \in {"a", "b"} : Start(c)
  \/ Conflict
  \/ PlanRow
  \/ Begin
  \/ Snapshot
  \/ Send
  \/ Wait
  \/ Finished
  \/ Refuse
  \/ Deviate
  \/ Look
  \/ \E i \in Slices : Cancel(i)
  \/ CancelRow
  \/ HandOver
  \/ Sent
  \/ Duplicate
  \/ OtherPrice
  \/ CapRefusal
  \/ VenueError
  \/ Halted
  \/ ReadFails
  \/ Row
  \/ FailedRow
  \/ Stop
  \/ Finish
  \/ Raise
  \/ Crash
  \/ \E i \in Slices : Fill(i)
  \/ Halt
  \/ Resume
  \/ WindowEnds

(* What must happen sooner or later: a live process goes on, the algorithm sends what is due and   *)
(* finishes, and somebody starts the run again and lifts a halt.                                   *)
Goes ==
  \/ Conflict \/ PlanRow \/ Begin \/ Snapshot \/ CancelRow \/ HandOver \/ Row \/ FailedRow
  \/ Stop \/ Finish
  \/ Raise /\ at = "refused"
Fair ==
  /\ WF_vars(Goes)
  /\ SF_vars(Send \/ (next = N /\ Finished))
  /\ WF_vars(Sent \/ Duplicate \/ Halted \/ (VenueError /\ known[next] = "unknown"))
  /\ WF_vars(Start("a"))
  /\ WF_vars(Resume)

Spec == Init /\ [][Next]_vars /\ Fair
=============================================================================
