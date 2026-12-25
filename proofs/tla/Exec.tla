-------------------------------- MODULE Exec --------------------------------
(* The model of services/execution/runtime.py: a process that writes its plan, *)
(* hands each child to the connector service and writes a journal row after    *)
(* each answer. One action is one row on disk or one call through a port, so   *)
(* the process can die between any two of them and be started again. The       *)
(* service and the algorithm may answer anything. Time is not counted: the     *)
(* window may end at any moment.                                               *)
EXTENDS Integers, FiniteSets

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
  ReadAgain,    \* _live: the clock is read again after the last wait, directly before the submit
  KeepPrice,    \* _live: the priced child is on disk before it is handed over, and a rerun repeats it
  AllAttempts   \* _reconcile, _cancel_own: they look at the children of every attempt

VARIABLES
  disk,         \* the content of the plan row on disk, or "none"
  torn,         \* the last line of the journal is half a line
  priced,       \* child -> its priced content is on disk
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
  at,           \* where it is: off, reading, planned, late_plan, deciding, pricing, due, ready, handed,
                \* answered, stopping, refused, closing, reporting
  state,        \* of the last attempt that began: none, PLANNED, RUNNING, DONE, EXPIRED, STOPPED
  next,         \* the next slice
  asked,        \* child -> how often this attempt handed it to the service
  cancels,      \* child -> how often this attempt asked to cancel it
  own,          \* child -> this attempt sent it and has not cancelled it. In the closing phase: it
                \* rested when that began, whichever attempt sent it, and no cancel was answered
  moved,        \* the next child has another price than when it was handed over first
  answer,       \* the last answer of the service to this attempt
  look,         \* what the last read of the halt file said: no, clear, halted
  owed,         \* a cancel was answered and its row is not written yet
  carry,        \* quantity skipped so far, when KeepQty is off
  said          \* the filled children in the report of this attempt, -1 before it or when not known

journal == <<disk, torn, priced>>
venue == <<known, orders, units, filled, gone>>
world == <<halt, over, byPlan>>
run == <<want, state, next, asked, cancels, own, moved, answer, look, owed, carry, said>>
vars == <<journal, venue, world, bad, at, run>>

Slices == 0..(N - 1)
Zero == [i \in Slices |-> 0]
None == [i \in Slices |-> FALSE]
Bad == bad < MaxBad /\ bad' = bad + 1

Init ==
  /\ disk = "none" /\ torn = FALSE /\ priced = None
  /\ known = [i \in Slices |-> "new"]
  /\ orders = Zero /\ units = Zero /\ filled = None /\ gone = None
  /\ halt = FALSE /\ over = FALSE /\ bad = 0 /\ byPlan \in BOOLEAN
  /\ want = "a" /\ at = "off" /\ state = "none" /\ next = 0
  /\ asked = Zero /\ cancels = Zero /\ own = None /\ moved = FALSE
  /\ answer = "none" /\ look = "no" /\ owed = FALSE /\ carry = 0 /\ said = -1

(* ExecutionRuntime.run, for the parent "a" or, by mistake, under the same id for "b". *)
Start(c) ==
  /\ at = "off" /\ at' = "reading" /\ want' = c /\ said' = -1
  /\ IF c = "a" THEN bad' = bad ELSE Bad
  /\ UNCHANGED <<journal, venue, world, state, next, asked, cancels, own, moved, answer, look, owed, carry>>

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
  /\ UNCHANGED <<torn, priced, venue, world, bad, run>>

(* The row `run_started`: a new attempt. *)
Begin ==
  /\ \/ at = "planned"
     \/ at = "reading" /\ Readable /\ (disk # "none" \/ ~PlanFirst)
  /\ at' = "deciding" /\ state' = "PLANNED" /\ next' = 0
  /\ asked' = Zero /\ cancels' = Zero /\ own' = None /\ moved' = FALSE
  /\ answer' = "none" /\ look' = "no" /\ owed' = FALSE /\ carry' = 0
  /\ UNCHANGED <<journal, venue, world, bad, want, said>>

(* MarketSource.snapshot, right after the clock was read. The window may end from here on: while *)
(* the market data, the algorithm or the cancel of an earlier child takes its time.              *)
Snapshot ==
  /\ at = "deciding" /\ ~over
  /\ at' = "pricing"
  /\ UNCHANGED <<journal, venue, world, bad, run>>

(* ExecutionAlgo.decide answers Send, Wait, Finish, Refuse, or something that is refused. *)
(* A child whose priced content is on disk is repeated as it stands there. Any other is priced   *)
(* now: from the touch, that is another price than one it was handed over with before.            *)
Send ==
  /\ at = "pricing" /\ next < N
  /\ at' = "due"
  /\ moved' \in (IF byPlan \/ priced[next] \/ known[next] = "new" THEN {FALSE} ELSE BOOLEAN)
  /\ UNCHANGED <<journal, venue, world, bad, want, state, next, asked, cancels, own, answer, look, owed, carry, said>>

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

(* After the window's end a refusal stops nothing: there is no child to send, only orders to cancel. *)
Refuse ==
  /\ at = "pricing" /\ Bad
  /\ at' = (IF over THEN "closing" ELSE "stopping")
  /\ UNCHANGED <<journal, venue, world, run>>

Deviate ==
  /\ at = "pricing" /\ Bad /\ at' = "refused"
  /\ UNCHANGED <<journal, venue, world, run>>

(* What the report counts and the last cancels reach: the children of every attempt.              *)
Mine(i) == AllAttempts \/ asked[i] > 0
AllFilled == \A i \in Slices : Mine(i) /\ filled[i]
Counted == Cardinality({i \in Slices : Mine(i) /\ filled[i]})

(* The sending phase is over: the algorithm has finished, or the window has. The clock says so at *)
(* the top of the loop, or when it is read again before the submit: that child is held back. A    *)
(* rerun of a parent that is filled has nothing to send at all.                                    *)
Closing ==
  \/ at = "closing"
  \/ at = "deciding" /\ over
  \/ at = "deciding" /\ next = 0 /\ AllAttempts /\ AllFilled
  \/ at \in {"due", "ready"} /\ over /\ ReadAgain

Rests(i) == orders[i] > 0 /\ ~filled[i] /\ ~gone[i]

(* ConnectorService.halted, read by _cancel_own before it cancels: before the next slice, or at *)
(* the end. Where the window ends in between, it is read for both. At the end every child of the *)
(* parent that rests is to be cancelled.                                                          *)
Look ==
  /\ ~owed /\ answer \notin {"error", "halted"}
  /\ look' = (IF halt THEN "halted" ELSE "clear")
  /\ \/ at = "due" /\ at' = "due" /\ own' = own
     \/ /\ Closing /\ over /\ at' = "closing"
        /\ own' = (IF AllAttempts THEN [i \in Slices |-> Rests(i)] ELSE own)
  /\ UNCHANGED <<journal, venue, world, bad, want, state, next, asked, cancels, moved, answer, owed, carry, said>>

(* Where a failed call leads. In the closing phase no slice has failed, so no row `slice_failed`. *)
Failed == IF at = "closing" /\ answer' = "error" THEN "stopping" ELSE "answered"

(* ConnectorService.cancel for a child of the parent: before the next slice, or at the end.       *)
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
        /\ answer' \in {"error", "halted"} /\ owed' = owed /\ at' = Failed
  /\ UNCHANGED <<journal, known, orders, units, filled, world, want, state, next, asked, moved, look, carry, said>>

(* The row `cancel_sent`. *)
CancelRow ==
  /\ owed /\ at \in {"due", "closing"} /\ owed' = FALSE
  /\ UNCHANGED <<journal, venue, world, bad, at, want, state, next, asked, cancels, own, moved, answer, look, carry, said>>

(* ORDER_UNKNOWN for a child that rests all the same: the reconcile after the cancels still lists  *)
(* it. That is a venue error, so the run stops.                                                    *)
StillOpen ==
  /\ at = "closing" /\ AllAttempts /\ look = "clear" /\ ~owed /\ answer = "not open"
  /\ \E i \in Slices : Rests(i)
  /\ \A i \in Slices : Rests(i) => ~own[i]

(* The row `slice_priced`: the child as it is about to be handed over, unless an earlier attempt   *)
(* wrote it.                                                                                       *)
PricedRow ==
  /\ KeepPrice /\ at = "due" /\ ~owed /\ ~priced[next]
  /\ priced' = [priced EXCEPT ![next] = TRUE]
  /\ at' = "ready"
  /\ UNCHANGED <<disk, torn, venue, world, bad, run>>

(* The clock is read and the child is handed to ConnectorService.submit. Nothing is waited for     *)
(* between the two, so they are one step. The window may still end while the service works.        *)
HandOver ==
  /\ at = "ready" \/ (at = "due" /\ ~owed /\ (KeepPrice => priced[next]))
  /\ ReadAgain => ~over
  /\ at' = "handed"
  /\ UNCHANGED <<journal, venue, world, bad, run>>

(* What ConnectorService.submit does and answers, one action for each kind of answer. *)
MayAsk == at = "handed"

Asked(what) ==
  /\ asked' = [asked EXCEPT ![next] = @ + 1]
  /\ own' = [own EXCEPT ![next] = what \in {"sent", "duplicate"}]
  /\ answer' = what /\ state' = "RUNNING" /\ look' = "no" /\ moved' = FALSE
  /\ at' = "answered"
  /\ UNCHANGED <<journal, filled, gone, over, byPlan, want, next, cancels, owed, said>>

Placed ==
  /\ orders' = [orders EXCEPT ![next] = @ + 1]
  /\ units' = [units EXCEPT ![next] = @ + 1 + carry]

Free == known[next] = "new" \/ ~SameId

Sent ==
  /\ MayAsk /\ ~halt /\ Free
  /\ Placed /\ known' = [known EXCEPT ![next] = "acked"]
  /\ Asked("sent") /\ UNCHANGED <<halt, bad, carry>>

(* An id that the service has: `duplicate` for the same content. Another price under the old id is *)
(* ORDER_DUPLICATE. With KeepPrice that cannot be, but for a journal from before the row           *)
(* `slice_priced`, which the model leaves out.                                                     *)
Duplicate ==
  /\ MayAsk /\ ~halt /\ ~Free /\ (moved \/ known[next] = "acked")
  /\ Asked(IF moved THEN "other" ELSE "duplicate")
  /\ UNCHANGED <<known, orders, units, halt, bad, carry>>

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
  /\ answer' \in {"error", "halted"} /\ at' = Failed
  /\ UNCHANGED <<journal, venue, world, want, state, next, asked, cancels, own, moved, look, owed, carry, said>>

(* The row after an answer: slice_sent, slice_duplicate, slice_skipped. *)
Row ==
  /\ at = "answered"
  /\ \/ answer \in {"sent", "duplicate", "cap"}
     \/ answer = "error" /\ ~ErrorStops /\ next < N
  /\ next' \in {next + 1} \cup (IF answer = "cap" /\ ~Skips THEN {next} ELSE {})
  /\ at' = (IF ~PlanFirst /\ disk = "none" THEN "late_plan" ELSE "deciding")
  /\ UNCHANGED <<journal, venue, world, bad, want, state, asked, cancels, own, moved, answer, look, owed, carry, said>>

(* The row `slice_failed`. *)
FailedRow ==
  /\ at = "answered" /\ answer = "error" /\ next < N
  /\ at' = "stopping"
  /\ UNCHANGED <<journal, venue, world, bad, run>>

(* The row `run_stopped`: after a halt, an error or a refusal of the algorithm. The fills are read *)
(* after it, for the report.                                                                        *)
Stop ==
  /\ \/ at = "stopping" \/ StillOpen
     \/ at = "answered" /\ answer \in {"halted", "other"}
     \/ at = "answered" /\ answer = "error" /\ next = N
     \/ at = "answered" /\ answer = "cap" /\ ~Skips
  /\ state' = "STOPPED" /\ at' = "reporting"
  /\ UNCHANGED <<journal, venue, world, bad, want, next, asked, cancels, own, moved, answer, look, owed, carry, said>>

(* The report of a stopped run. When its reads fail it says that the fills are not known.         *)
Report ==
  /\ at = "reporting" /\ at' = "off" /\ said' = Counted
  /\ UNCHANGED <<journal, venue, world, bad, want, state, next, asked, cancels, own, moved, answer, look, owed, carry>>

ReportFails ==
  /\ at = "reporting" /\ Bad /\ at' = "off"
  /\ UNCHANGED <<journal, venue, world, run>>

(* The rows `run_done` and `run_expired`, with the fills that the report tells. Before them each  *)
(* child of the parent that rests was cancelled, unless the halt file was there.                   *)
Finish ==
  /\ Closing /\ ~owed /\ answer \notin {"error", "halted"}
  /\ \/ at = "closing" /\ look = "halted"
     \/ \A i \in Slices : ~((AllAttempts \/ own[i]) /\ Rests(i))
  /\ state' = (IF AllFilled THEN "DONE" ELSE "EXPIRED")
  /\ at' = "off" /\ said' = Counted
  /\ UNCHANGED <<journal, venue, world, bad, want, next, asked, cancels, own, moved, answer, look, owed, carry>>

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
  /\ UNCHANGED <<disk, priced, venue, world, run>>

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
  \/ PricedRow
  \/ HandOver
  \/ Sent
  \/ Duplicate
  \/ CapRefusal
  \/ VenueError
  \/ Halted
  \/ ReadFails
  \/ Row
  \/ FailedRow
  \/ Stop
  \/ Report
  \/ ReportFails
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
  \/ Conflict \/ PlanRow \/ Begin \/ Snapshot \/ CancelRow \/ PricedRow \/ HandOver \/ Row
  \/ FailedRow \/ Stop \/ Report \/ Finish
  \/ Raise /\ at = "refused"
Fair ==
  /\ WF_vars(Goes)
  /\ SF_vars(Send \/ (next = N /\ Finished))
  /\ WF_vars(Sent \/ Duplicate \/ Halted \/ (VenueError /\ known[next] = "unknown"))
  /\ WF_vars(Start("a"))
  /\ WF_vars(Resume)

Spec == Init /\ [][Next]_vars /\ Fair
=============================================================================
