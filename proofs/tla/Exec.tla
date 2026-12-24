-------------------------------- MODULE Exec --------------------------------
(* The run of a parent order: a process that writes its plan, hands each child *)
(* to the connector service and writes a journal row after each answer. One    *)
(* action is one row on disk or one call of the service, so the process can    *)
(* die between any two of them and be started again. The service and the       *)
(* algorithm may answer anything. Time is not counted: the window may end at   *)
(* any moment.                                                                 *)
EXTENDS Naturals, FiniteSets

CONSTANTS
  N,            \* slices of the plan
  MaxBad,       \* how many bad things may happen: a death, a refusal, an error, a halt
  (* The protections. TRUE is the code; a rule must break when its own is off. *)
  PlanFirst,    \* the plan row is on disk before the first child is sent
  CheckPlan,    \* a rerun compares its content with the plan row and refuses a torn line
  SameId,       \* a rerun sends a child under the id it had
  HaltStops,    \* after CONNECTOR_HALTED nothing is written, cancels included
  ErrorStops,   \* after a venue error nothing is sent
  Skips,        \* a cap refusal skips the slice: it is not tried again and does not stop the run
  KeepQty,      \* a skipped quantity is not added to the next child
  Final         \* a finished run ends

VARIABLES
  disk,         \* the content of the plan row on disk, or "none"
  torn,         \* the last line of the journal is half a line
  known,        \* child -> what the service has journaled: new, acked, unknown
  orders,       \* child -> its orders at the venue
  units,        \* child -> its quantity at the venue, in planned quantities
  filled,       \* child -> it is filled
  gone,         \* child -> it was cancelled at the venue
  halt,         \* the account is halted
  over,         \* the window has ended
  bad,          \* bad things so far
  (* the run *)
  want,         \* the content this run was started with
  at,           \* where the process is: off, reading, planned, deciding, due, answered, closing
  state,        \* of the last attempt that began: none, PLANNED, RUNNING, DONE, EXPIRED, STOPPED
  next,         \* the next slice
  asked,        \* child -> how often this attempt handed it to the service
  cancels,      \* child -> how often this attempt asked to cancel it
  answer,       \* the last answer of the service to this attempt
  carry         \* quantity skipped so far, when KeepQty is off

venue == <<known, orders, units, filled, gone>>
world == <<halt, over>>
run == <<want, state, next, asked, cancels, answer, carry>>
vars == <<disk, torn, venue, world, bad, at, run>>

Slices == 0..(N - 1)
Zero == [i \in Slices |-> 0]
Bad == bad < MaxBad /\ bad' = bad + 1

Init ==
  /\ disk = "none" /\ torn = FALSE
  /\ known = [i \in Slices |-> "new"]
  /\ orders = Zero /\ units = Zero
  /\ filled = [i \in Slices |-> FALSE] /\ gone = [i \in Slices |-> FALSE]
  /\ halt = FALSE /\ over = FALSE /\ bad = 0
  /\ want = "a" /\ at = "off" /\ state = "none" /\ next = 0
  /\ asked = Zero /\ cancels = Zero /\ answer = "none" /\ carry = 0

(* The process starts, for the parent "a" or, by mistake, under the same id for "b". *)
Start(c) ==
  /\ at = "off" /\ at' = "reading" /\ want' = c
  /\ IF c = "a" THEN bad' = bad ELSE Bad
  /\ UNCHANGED <<disk, torn, venue, world, state, next, asked, cancels, answer, carry>>

Readable == CheckPlan => (~torn /\ disk \in {"none", want})

(* EXEC_PARENT_CONFLICT: another content, or a torn line. Nothing changes. *)
Conflict ==
  /\ at = "reading" /\ ~Readable
  /\ at' = "off"
  /\ UNCHANGED <<disk, torn, venue, world, bad, run>>

PlanRow ==
  /\ at = (IF PlanFirst THEN "reading" ELSE "first") /\ Readable /\ disk = "none"
  /\ disk' = want
  /\ at' = (IF PlanFirst THEN "planned" ELSE "deciding")
  /\ UNCHANGED <<torn, venue, world, bad, run>>

(* The row `run_started`: a new attempt. *)
Begin ==
  /\ \/ at = "planned"
     \/ at = "reading" /\ Readable /\ (disk # "none" \/ ~PlanFirst)
  /\ at' = "deciding" /\ state' = "PLANNED" /\ next' = 0
  /\ asked' = Zero /\ cancels' = Zero /\ answer' = "none" /\ carry' = 0
  /\ UNCHANGED <<disk, torn, venue, world, bad, want>>

(* The algorithm sends the next slice: the row `slice_due`. *)
Due ==
  /\ at = "deciding" /\ next < N /\ ~over
  /\ at' = "due"
  /\ UNCHANGED <<disk, torn, venue, world, bad, run>>

Asked(what) ==
  /\ asked' = [asked EXCEPT ![next] = @ + 1]
  /\ answer' = what /\ state' = "RUNNING"
  /\ at' = "answered"
  /\ UNCHANGED <<disk, torn, filled, gone, over, want, next, cancels>>

Placed ==
  /\ orders' = [orders EXCEPT ![next] = @ + 1]
  /\ units' = [units EXCEPT ![next] = @ + 1 + carry]

Free == known[next] = "new" \/ ~SameId

(* ConnectorService.submit, one action for each kind of answer. *)
Sent ==
  /\ at = "due" /\ ~halt /\ Free
  /\ Placed /\ known' = [known EXCEPT ![next] = "acked"]
  /\ Asked("sent") /\ UNCHANGED <<halt, bad, carry>>

Duplicate ==
  /\ at = "due" /\ ~halt /\ ~Free /\ known[next] = "acked"
  /\ Asked("duplicate") /\ UNCHANGED <<known, orders, units, halt, bad, carry>>

CapRefusal ==
  /\ at = "due" /\ ~halt /\ Free /\ Bad
  /\ carry' = (IF KeepQty THEN carry ELSE carry + 1)
  /\ Asked("cap") /\ UNCHANGED <<known, orders, units, halt>>

(* A venue error. The order may be there or not, and the service may know which or not. *)
VenueError ==
  /\ at = "due" /\ ~halt
  /\ \/ UNCHANGED <<known, orders, units>> /\ (IF known[next] = "unknown" THEN bad' = bad ELSE Bad)
     \/ Free /\ Bad /\ known' = [known EXCEPT ![next] = "unknown"] /\ UNCHANGED <<orders, units>>
     \/ Free /\ Bad /\ known' = [known EXCEPT ![next] = "unknown"] /\ Placed
  /\ Asked("error") /\ UNCHANGED <<halt, carry>>

Halted ==
  /\ at = "due" /\ halt
  /\ Asked("halted") /\ UNCHANGED <<known, orders, units, halt, bad, carry>>

(* The row after the answer: slice_sent, slice_duplicate, slice_skipped, slice_failed. *)
Row ==
  /\ at = "answered"
  /\ \/ answer \in {"sent", "duplicate", "cap"}
     \/ answer = "error" /\ ~ErrorStops
  /\ next' \in {next + 1} \cup (IF answer = "cap" /\ ~Skips THEN {next} ELSE {})
  /\ at' = (IF ~PlanFirst /\ disk = "none" THEN "first" ELSE "deciding")
  /\ UNCHANGED <<disk, torn, venue, world, bad, want, state, asked, cancels, answer, carry>>

(* The row `run_stopped`: after an error or a halt, or when the algorithm refuses. *)
Stop ==
  /\ \/ at \in {"answered", "closing"} /\ answer \in {"error", "halted"} /\ bad' = bad
     \/ at \in {"deciding", "closing"} /\ Bad
     \/ at = "answered" /\ answer = "cap" /\ ~Skips /\ bad' = bad
  /\ state' = "STOPPED" /\ at' = "off"
  /\ UNCHANGED <<disk, torn, venue, world, want, next, asked, cancels, answer, carry>>

(* The window has ended, every slice was handed over, or the algorithm finishes early. *)
Close ==
  /\ \/ at = "deciding" /\ (next = N \/ over) /\ bad' = bad
     \/ at = "deciding" /\ next < N /\ Bad
     \/ at = "answered" /\ answer = "halted" /\ ~HaltStops /\ bad' = bad
     \/ at = "off" /\ state = "STOPPED" /\ ~Final /\ bad' = bad
  /\ at' = "closing"
  /\ UNCHANGED <<disk, torn, venue, world, run>>

Rests(i) == orders[i] > 0 /\ ~filled[i] /\ ~gone[i]

(* ConnectorService.cancel for a child that rests. *)
Cancel(i) ==
  /\ at = "closing" /\ Rests(i) /\ cancels[i] = 0
  /\ answer \notin {"error", "halted"} \/ ~HaltStops
  /\ cancels' = [cancels EXCEPT ![i] = 1]
  /\ \/ gone' = [gone EXCEPT ![i] = TRUE] /\ answer' = "cancelled" /\ bad' = bad
     \/ gone' = gone /\ answer' = "error" /\ Bad
     \/ gone' = gone /\ halt /\ answer' = "halted" /\ bad' = bad
  /\ UNCHANGED <<disk, torn, known, orders, units, filled, world, at, want, state, next, asked, carry>>

(* The rows `run_done` and `run_expired`. *)
Finish ==
  /\ at = "closing" /\ answer \notin {"error", "halted"}
  /\ \A i \in Slices : ~Rests(i)
  /\ state' = (IF \A i \in Slices : filled[i] THEN "DONE" ELSE "EXPIRED")
  /\ at' = "off"
  /\ UNCHANGED <<disk, torn, venue, world, bad, want, next, asked, cancels, answer, carry>>

(* The process dies, between two steps or in the middle of a row. *)
Crash ==
  /\ at # "off" /\ Bad
  /\ at' = "off" /\ torn' \in {torn, TRUE}
  /\ UNCHANGED <<disk, venue, world, run>>

Fill(i) ==
  /\ Rests(i) /\ filled' = [filled EXCEPT ![i] = TRUE]
  /\ UNCHANGED <<disk, torn, known, orders, units, gone, world, bad, at, run>>

(* A person halts the account, or lifts the halt. *)
Halt ==
  /\ ~halt /\ Bad /\ halt' = TRUE
  /\ UNCHANGED <<disk, torn, venue, over, at, run>>

Resume ==
  /\ halt /\ halt' = FALSE
  /\ UNCHANGED <<disk, torn, venue, over, bad, at, run>>

WindowEnds ==
  /\ ~over /\ over' = TRUE
  /\ UNCHANGED <<disk, torn, venue, halt, bad, at, run>>

Next ==
  \/ \E c \in {"a", "b"} : Start(c)
  \/ Conflict
  \/ PlanRow
  \/ Begin
  \/ Due
  \/ Sent
  \/ Duplicate
  \/ CapRefusal
  \/ VenueError
  \/ Halted
  \/ Row
  \/ Stop
  \/ Close
  \/ \E i \in Slices : Cancel(i)
  \/ Finish
  \/ Crash
  \/ \E i \in Slices : Fill(i)
  \/ Halt
  \/ Resume
  \/ WindowEnds

(* What must happen sooner or later: a live process goes on, somebody starts it again and lifts a halt. *)
Goes == Conflict \/ PlanRow \/ Begin \/ Due \/ Sent \/ Duplicate \/ Halted \/ Row \/ Stop \/ Close \/ Finish
Fair ==
  /\ WF_vars(Goes)
  /\ WF_vars(\E i \in Slices : Cancel(i))
  /\ WF_vars(Start("a"))
  /\ WF_vars(Resume)

Spec == Init /\ [][Next]_vars /\ Fair
=============================================================================
