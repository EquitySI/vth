---------------------------- MODULE ExecProfile ----------------------------
(* The model of services/execution/profile_run.py with profiles/starting.py,  *)
(* order_desk.py and own_orders.py: a process that works one order by an      *)
(* execution profile, and its statements EXP-R10, EXP-R15 and EXP-R16 of      *)
(* logic.json. One action is one row on disk or one call through a port, so   *)
(* the process can die between any two of them and be started again. The      *)
(* algorithm may ask for anything. Time is not counted: a run may end, and it *)
(* may give up waiting, at any moment. Quantities are whole units.            *)
(* StartSpec at the end is a second, small model: several commands for the    *)
(* same order and profile at once, up to where each works a run (EXP-R18,     *)
(* EXP-R19, EXP-R21). BarSpec is a third one: the runs of a live session over *)
(* the bars (live_profile_runs.py), and EXP-R13. The three share no variable  *)
(* and each leaves the others' alone.                                          *)
EXTENDS Integers, FiniteSets

CONSTANTS
  Q,            \* the quantity of the order
  N,            \* how many orders it may make
  MaxBad,       \* how many bad things may happen: a death, a lost answer, a halt, a stop, an update
  (* The protections. TRUE is the code; a rule must break when its own is off. *)
  CountSent,    \* rules.largest: an order without a result counts with all that it may still fill
  WaitResult,   \* ProfileRun._turn: nothing new goes out while a result is missing
  ShowUnknown,  \* ProfileRun._end: what may still be filled is in the last row
  HaltStops,    \* ProfileRun._too_late, OrderDesk.take_back: a halt is read right before each write
  StopStops,    \* ProfileRun._too_late: a stop is read right before each send
  OneCancel,    \* OrderDesk.take_back: a cancel that may be at the venue is not sent again
  KeepStart,    \* starting._again: a rerun goes by the first row, not by what is installed
  CheckPick,    \* profile_journal.find_started: another profile under the same id is refused
  CountFull,    \* OwnOrders.read: an order that was answered as filled counts whole
  (* commands that overlap *)
  C,            \* how many commands for one order and one profile
  Seconds,      \* how many seconds pass: a derived id holds the second
  OneOrder,     \* profile_journal.held_order: one command without a parent id at a time
  SeeStarting,  \* profile_journal.held_order: none without an id while one with an id starts
  SkipEnded,    \* profile_journal.refuse_an_ended_run: without a parent id no ended run
  (* the runs of a live session over bars; Q is the most that a symbol may hold *)
  Bars,         \* how many bars are decided
  StandDown,    \* SessionRuns.before_bar: nothing of a run is open when a bar is decided
  EndTurned,    \* Runs.follow: a run that the decision does not want ends
  Resize,       \* Runs.follow: a run that goes on is for what it filled and what is still wanted
  KeepClock,    \* ProfileRun.resize: a run that goes on keeps its first row
  SmallerFirst  \* Runs.startable: a run waits for the sales that were there when it was first wanted

VARIABLES
  (* on disk *)
  installed,    \* the version of the profile that is the newest here: 1 or 2
  first,        \* the version in the first row, 0 before it
  size,         \* order -> the quantity in its row, 0 without one
  done,         \* order -> a row says that its result is known
  line,         \* order -> it has its line in the send journal of the service
  full,         \* order -> the send was answered as filled, and that is kept on disk
  (* the venue *)
  venue,        \* order -> none, open, over
  hidden,       \* order -> it is there and the venue does not show it yet
  filled,       \* order -> what it filled
  landing,      \* order -> a cancel is on its way to it
  (* the world *)
  halt, stop, bad,
  (* the process *)
  at,           \* off, reading, planned, running, ordered, taking
  state,        \* of the last attempt that began: none, RUNNING, DONE, EXPIRED, STOPPED
  want,         \* the profile of the command: same, other
  follows,      \* the version it goes by
  cur,          \* the order of its last row, which is handed over or taken back next
  sure,         \* order -> known to be open
  acked,        \* order -> the venue has said that it has it
  closed,       \* order -> the venue has said that it can trade no more
  final,        \* order -> the venue has said its result
  told,         \* order -> what is known to be filled; the row of its result keeps it
  seen,         \* the orders in the last list of open orders
  listed,       \* that list is read, and the fills after it are not
  absent,       \* order -> the venue had it before the last whole read, whose list does not show it
  cancels,      \* order -> how many cancels of this attempt reached the venue
  said,         \* the filled and the unknown quantity of the last row of the run
  (* commands that overlap: starting.work_to_the_end, only in StartSpec *)
  sStep,        \* command -> new, looking, looked, locked, checked, working, done, refused, dead
  sNamed,       \* command -> it has --parent-id p1
  sRun,         \* command -> the run that it means: 0 is p1, else the second of its derived id
  sSent,        \* command -> it made an order
  sMet,         \* the pairs of commands that were there at the same time
  sRows,        \* run -> none, open, ended
  sLock,        \* run -> the command that has its lock, 0 when it is free
  sOrder,       \* the command that has the lock of the order, 0 when it is free
  sNow,         \* the second
  (* the runs of a live session over bars, only in BarSpec *)
  bNo,          \* the bar that was decided last, 0 before the first
  bWant,        \* symbol -> what that decision wants it to hold
  bHas,         \* symbol -> what the account holds
  bRuns,        \* symbol -> the run in the memory of the process
  bOrders,      \* symbol -> its order without a result: the row on disk and the venue
  bUp,          \* the process lives
  bHalt, bStop, bBad

files == <<installed, first, size, done, line, full>>
there == <<venue, hidden, filled, landing>>
world == <<halt, stop, bad>>
knows == <<sure, acked, closed, final, told, seen, listed, absent, cancels>>
run == <<state, want, follows, cur, said>>
vars == <<files, there, world, at, knows, run>>
starts == <<sStep, sNamed, sRun, sSent, sMet, sRows, sLock, sOrder, sNow>>
bars == <<bNo, bWant, bHas, bRuns, bOrders, bUp, bHalt, bStop, bBad>>

Syms == 1..2
NoRunOf == [side |-> "none", qty |-> 0, did |-> 0, began |-> 0, waits |-> {}]
NoOrderOf == [row |-> FALSE, side |-> "none", size |-> 0, got |-> 0, there |-> "none", asked |-> 0]
BarBegins(has) ==
  /\ bNo = 0 /\ bWant = has /\ bHas = has
  /\ bRuns = [s \in Syms |-> NoRunOf] /\ bOrders = [s \in Syms |-> NoOrderOf]
  /\ bUp = TRUE /\ bHalt = FALSE /\ bStop = FALSE /\ bBad = 0

Commands == 1..C
Runs == 0..Seconds
Orders == 0..(N - 1)
None == [i \in Orders |-> FALSE]
Zero == [i \in Orders |-> 0]
Bad == bad < MaxBad /\ bad' = bad + 1

RECURSIVE Sum(_, _)
Sum(f, S) == IF S = {} THEN 0 ELSE LET i == CHOOSE i \in S : TRUE IN f[i] + Sum(f, S \ {i})

Rowed == {i \in Orders : size[i] > 0}
Undone == {i \in Rowed : ~done[i]}
Unknown == {i \in Undone : ~sure[i]}
May(i) == IF done[i] THEN told[i] ELSE IF sure[i] \/ CountSent THEN size[i] ELSE told[i]
Counted == Sum([i \in Orders |-> May(i)], Rowed)
Filled == Sum(told, Rowed)
Rest == Sum([i \in Orders |-> size[i] - told[i]], Undone)

(* The process is gone, and with it all that is in no row. *)
Forgets ==
  /\ at' = "off" /\ told' = [i \in Orders |-> IF done[i] THEN told[i] ELSE 0]
  /\ sure' = None /\ closed' = None /\ final' = None /\ absent' = None /\ cancels' = Zero
  /\ seen' = {} /\ listed' = FALSE /\ acked' = acked

StartInit ==
  /\ sStep = [c \in Commands |-> "new"] /\ sNamed = [c \in Commands |-> FALSE]
  /\ sRun = [c \in Commands |-> 0] /\ sSent = [c \in Commands |-> FALSE] /\ sMet = {}
  /\ sRows = [r \in Runs |-> "none"] /\ sLock = [r \in Runs |-> 0] /\ sOrder = 0 /\ sNow = 1

RunInit ==
  /\ installed = 1 /\ first = 0 /\ size = Zero /\ done = None /\ line = None /\ full = None
  /\ venue = [i \in Orders |-> "none"] /\ hidden = None /\ filled = Zero /\ landing = None
  /\ halt = FALSE /\ stop = FALSE /\ bad = 0
  /\ at = "off" /\ state = "none" /\ want = "same" /\ follows = 0 /\ cur = 0 /\ said = <<0, 0>>
  /\ sure = None /\ acked = None /\ closed = None /\ final = None /\ told = Zero
  /\ seen = {} /\ listed = FALSE /\ absent = None /\ cancels = Zero

Init == StartInit /\ RunInit /\ BarBegins([s \in Syms |-> 0])

(* ------------------------------------------------ the start: starting.work_to_the_end *)

(* The command, or by mistake the command with another profile under the same id. *)
Start(pick) ==
  /\ at = "off" /\ at' = "reading" /\ want' = pick
  /\ (pick = "other") => first > 0
  /\ IF pick = "other" THEN Bad ELSE bad' = bad
  /\ stop' = FALSE        \* the stop was for the process that is gone
  /\ UNCHANGED <<files, there, halt, knows, state, follows, cur, said>>
  /\ UNCHANGED starts

(* EXEC_PARENT_CONFLICT. *)
Conflict ==
  /\ at = "reading" /\ want = "other" /\ CheckPick /\ Forgets
  /\ UNCHANGED <<files, there, world, run>>
  /\ UNCHANGED starts

(* The row `profile_plan`. *)
PlanRow ==
  /\ at = "reading" /\ first = 0 /\ first' = installed /\ at' = "planned"
  /\ UNCHANGED <<installed, size, done, line, full, there, world, knows, run>>
  /\ UNCHANGED starts

(* The row `profile_started`, and OrderDesk.resume: what an earlier attempt left is not known. *)
Begin ==
  /\ \/ at = "planned"
     \/ at = "reading" /\ first > 0 /\ (want = "other" => ~CheckPick)
  /\ at' = "running" /\ state' = "RUNNING"
  /\ follows' = (IF KeepStart THEN first ELSE installed)
  /\ cur' = 0 /\ said' = <<0, 0>>
  /\ UNCHANGED <<files, there, world, knows, want>>
  /\ UNCHANGED starts

(* ------------------------------------------------ the reads: OwnOrders.read *)

ReadOpen ==
  /\ at = "running" /\ listed' = TRUE
  /\ seen' = {i \in Rowed : venue[i] = "open" /\ ~hidden[i]}
  /\ UNCHANGED <<files, there, world, at, run, sure, acked, closed, final, told, absent, cancels>>
  /\ UNCHANGED starts

(* The fills are read after the list, so an order that is not in it has all its fills here: that is *)
(* taken of the venue. Only of an order that was answered as filled the list may be behind.       *)
ReadFills ==
  /\ at = "running" /\ listed /\ listed' = FALSE /\ seen' = {}
  /\ \E late \in SUBSET {i \in Orders : full[i]} :
       told' = [i \in Orders |-> IF hidden[i] \/ i \in late THEN told[i] ELSE filled[i]]
  /\ sure' = [i \in Orders |-> i \in seen /\ ~done[i] /\ ~closed[i] /\ (cancels[i] = 0 \/ ~OneCancel)]
  /\ acked' = [i \in Orders |-> acked[i] \/ i \in seen]
  /\ absent' = [i \in Orders |-> i \notin seen /\ (closed[i] \/ acked[i])]
  /\ UNCHANGED <<files, there, world, at, run, closed, final, cancels>>
  /\ UNCHANGED starts

(* ConnectorService.find_order, after the fills, where the connector can look an order up. *)
Find(i) ==
  /\ at = "running" /\ ~listed /\ i \in Undone /\ venue[i] # "none" /\ ~hidden[i]
  /\ told' = [told EXCEPT ![i] = filled[i]] /\ acked' = [acked EXCEPT ![i] = TRUE]
  /\ final' = [final EXCEPT ![i] = venue[i] = "over"]
  /\ sure' = [sure EXCEPT ![i] = venue[i] = "open" /\ ~closed[i] /\ cancels[i] = 0]
  /\ UNCHANGED <<files, there, world, at, run, closed, seen, listed, absent, cancels>>
  /\ UNCHANGED starts

(* The row `profile_settled`: all is filled, the send was answered as filled, the venue said the  *)
(* result, or the venue had the order and its list does not show it any more.                     *)
Whole(i) == full[i] /\ CountFull
Result(i) ==
  told[i] = size[i] \/ Whole(i) \/ final[i] \/ absent[i]
SettledRow(i) ==
  /\ at = "running" /\ i \in Undone /\ Result(i)
  /\ done' = [done EXCEPT ![i] = TRUE]
  /\ told' = [told EXCEPT ![i] = IF Whole(i) THEN size[i] ELSE @]
  /\ sure' = [sure EXCEPT ![i] = FALSE] /\ acked' = [acked EXCEPT ![i] = FALSE]
  /\ closed' = [closed EXCEPT ![i] = FALSE] /\ final' = [final EXCEPT ![i] = FALSE]
  /\ absent' = [absent EXCEPT ![i] = FALSE] /\ cancels' = [cancels EXCEPT ![i] = 0]
  /\ UNCHANGED <<installed, first, size, line, full, there, world, at, run, seen, listed>>
  /\ UNCHANGED starts

(* ------------------------------------------------ an order: OrderDesk.place *)

(* The row `profile_order`, for the next id and a quantity that the hard rules let out. The last  *)
(* order is for what is left for sure.                                                            *)
OrderRow(q, last) ==
  /\ at = "running" /\ cur' = Cardinality(Rowed) /\ cur' < N
  /\ WaitResult => Unknown = {}
  /\ q > 0 /\ Counted + q <= Q
  /\ last /\ WaitResult => Undone = {}
  /\ size' = [size EXCEPT ![cur'] = q] /\ at' = "ordered" /\ listed' = FALSE
  /\ UNCHANGED <<installed, first, done, line, full, there, world, state, want, follows, said>>
  /\ UNCHANGED <<sure, acked, closed, final, told, seen, absent, cancels>>
  /\ UNCHANGED starts

MaySend == (HaltStops => ~halt) /\ (StopStops => ~stop)

(* ConnectorService.submit has its line on disk, and the order is at the venue or not. `says` is  *)
(* what the process hears: sent, rejected, or unknown.                                            *)
Submit(says, placed, hides) ==
  /\ at = "ordered" /\ MaySend /\ at' = "running"
  /\ line' = [line EXCEPT ![cur] = TRUE]
  /\ venue' = [venue EXCEPT ![cur] = IF placed THEN "open" ELSE "none"]
  /\ hidden' = [hidden EXCEPT ![cur] = hides]
  /\ (hides => placed /\ says = "unknown") /\ (says = "sent" => placed) /\ (says = "rejected" => ~placed)
  /\ sure' = [sure EXCEPT ![cur] = says = "sent"]
  /\ acked' = [acked EXCEPT ![cur] = says = "sent"]
  /\ final' = [final EXCEPT ![cur] = says = "rejected"]
  /\ IF says = "unknown" THEN Bad ELSE bad' = bad
  /\ UNCHANGED <<installed, first, size, done, full, filled, landing, halt, stop, run,
                 closed, told, seen, listed, absent, cancels>>
  /\ UNCHANGED starts

(* A guard, a halt or a stop refused it before its line: nothing was sent. *)
NoSubmit ==
  /\ at = "ordered" /\ at' = "running"
  /\ UNCHANGED <<files, there, world, knows, run>>
  /\ UNCHANGED starts

(* The row `profile_not_sent`: the send journal does not have it. *)
NotSentRow(i) ==
  /\ at = "running" /\ i \in Undone /\ ~line[i]
  /\ done' = [done EXCEPT ![i] = TRUE] /\ UNCHANGED <<installed, first, size, line, full>>
  /\ UNCHANGED <<there, world, at, knows, run>>
  /\ UNCHANGED starts

(* The venue has answered that the order is filled: the order audit has that answer. *)
Heard ==
  /\ at = "running" /\ cur \in Undone /\ sure[cur] /\ filled[cur] = size[cur] /\ ~full[cur]
  /\ full' = [full EXCEPT ![cur] = TRUE]
  /\ UNCHANGED <<installed, first, size, done, line, there, world, at, knows, run>>
  /\ UNCHANGED starts

(* The row `profile_sent`; `over` when the answer was a final state, as after a whole fill. *)
SentRow(over) ==
  /\ at = "running" /\ acked[cur] /\ (over => venue[cur] = "over")
  /\ closed' = [closed EXCEPT ![cur] = over] /\ sure' = [sure EXCEPT ![cur] = ~over]
  /\ sure[cur]
  /\ UNCHANGED <<files, there, world, at, run, acked, final, told, seen, listed, absent, cancels>>
  /\ UNCHANGED starts

(* ------------------------------------------------ a cancel: OrderDesk.take_back *)

(* The row `profile_take_back`. *)
TakeBackRow(i) ==
  /\ at = "running" /\ i \in Undone /\ sure[i] /\ at' = "taking" /\ cur' = i
  /\ listed' = FALSE
  /\ UNCHANGED <<files, there, world, state, want, follows, said>>
  /\ UNCHANGED <<sure, acked, closed, final, told, seen, absent, cancels>>
  /\ UNCHANGED starts

(* ConnectorService.cancel reached the venue, or may have. *)
Cancel(says, lands) ==
  /\ at = "taking" /\ (HaltStops => ~halt) /\ at' = "running"
  /\ cancels' = [cancels EXCEPT ![cur] = @ + 1]
  /\ sure' = [sure EXCEPT ![cur] = FALSE]
  /\ venue' = [venue EXCEPT ![cur] = IF lands = "now" /\ @ = "open" THEN "over" ELSE @]
  /\ landing' = [landing EXCEPT ![cur] = lands = "later"]
  /\ closed' = [closed EXCEPT ![cur] = @ \/ says = "cancelled"]
  /\ says = "cancelled" => venue[cur] = "open" /\ lands = "now"
  /\ says = "unknown" /\ venue[cur] = "open" => bad < MaxBad
  /\ bad' = bad + (IF says = "unknown" /\ venue[cur] = "open" THEN 1 ELSE 0)
  /\ UNCHANGED <<files, hidden, filled, halt, stop, run, acked, final, told, seen, listed, absent>>
  /\ UNCHANGED starts

(* Refused before it was sent: a halt, or a venue that is busy. *)
NoCancel ==
  /\ at = "taking" /\ at' = "running"
  /\ UNCHANGED <<files, there, world, knows, run>>
  /\ UNCHANGED starts

(* ------------------------------------------------ the last row: ProfileRun._end *)

End(how) ==
  /\ at = "running" /\ Forgets /\ state' = how
  /\ how # "STOPPED" => Undone = {}
  /\ how = "EXPIRED" => Filled < Q
  /\ said' = <<Filled, IF ShowUnknown THEN Rest ELSE 0>>
  /\ UNCHANGED <<files, there, world, want, follows, cur>>
  /\ UNCHANGED starts

(* ------------------------------------------------ the world *)

(* The process dies, between two steps. What it knew is gone. *)
Crash ==
  /\ at # "off" /\ Bad /\ Forgets
  /\ UNCHANGED <<files, there, halt, stop, run>>
  /\ UNCHANGED starts

Fill(i, q) ==
  /\ venue[i] = "open" /\ q > 0 /\ filled[i] + q <= size[i]
  /\ filled' = [filled EXCEPT ![i] = @ + q]
  /\ venue' = [venue EXCEPT ![i] = IF filled[i] + q = size[i] THEN "over" ELSE "open"]
  /\ UNCHANGED <<files, hidden, landing, world, at, knows, run>>
  /\ UNCHANGED starts

(* An order without an answer shows up. *)
Show(i) ==
  /\ hidden[i] /\ hidden' = [hidden EXCEPT ![i] = FALSE]
  /\ UNCHANGED <<files, venue, filled, landing, world, at, knows, run>>
  /\ UNCHANGED starts

(* A cancel without an answer arrives. *)
Land(i) ==
  /\ landing[i] /\ landing' = [landing EXCEPT ![i] = FALSE]
  /\ venue' = [venue EXCEPT ![i] = IF @ = "open" THEN "over" ELSE @]
  /\ UNCHANGED <<files, hidden, filled, world, at, knows, run>>
  /\ UNCHANGED starts

(* The rest of an order that crossed ends by itself, before its answer is told. *)
Lapse(i) ==
  /\ venue[i] = "open" /\ i = cur /\ sure[i] /\ venue' = [venue EXCEPT ![i] = "over"]
  /\ UNCHANGED <<files, hidden, filled, landing, world, at, knows, run>>
  /\ UNCHANGED starts

Halt ==
  /\ ~halt /\ Bad /\ halt' = TRUE
  /\ UNCHANGED <<files, there, stop, at, knows, run>>
  /\ UNCHANGED starts

Stop ==
  /\ ~stop /\ at # "off" /\ Bad /\ stop' = TRUE
  /\ UNCHANGED <<files, there, halt, at, knows, run>>
  /\ UNCHANGED starts

(* A plugin brings a newer version. *)
Update ==
  /\ installed = 1 /\ Bad /\ installed' = 2
  /\ UNCHANGED <<first, size, done, line, full, there, halt, stop, at, knows, run>>
  /\ UNCHANGED starts

Process ==
  \/ Conflict \/ PlanRow \/ Begin \/ ReadOpen \/ ReadFills
  \/ \E i \in Orders : Find(i) \/ SettledRow(i) \/ NotSentRow(i) \/ TakeBackRow(i)
  \/ \E q \in 1..Q, last \in BOOLEAN : OrderRow(q, last)
  \/ \E says \in {"sent", "rejected", "unknown"}, placed, hides \in BOOLEAN : Submit(says, placed, hides)
  \/ NoSubmit
  \/ Heard
  \/ \E over \in BOOLEAN : SentRow(over)
  \/ \E says \in {"cancelled", "unknown"}, lands \in {"now", "later", "never"} : Cancel(says, lands)
  \/ NoCancel
  \/ \E how \in {"DONE", "EXPIRED", "STOPPED"} : End(how)

Next ==
  \/ \E pick \in {"same", "other"} : Start(pick)
  \/ Process
  \/ Crash
  \/ \E i \in Orders : (\E q \in 1..Q : Fill(i, q)) \/ Show(i) \/ Land(i) \/ Lapse(i)
  \/ Halt \/ Stop \/ Update

(* The command is started, and a live process goes on until it ends. *)
Fair ==
  /\ WF_vars(Start("same") /\ UNCHANGED bars) /\ WF_vars(Process /\ UNCHANGED bars)
  /\ SF_vars(UNCHANGED bars /\ \E how \in {"DONE", "EXPIRED", "STOPPED"} : End(how))
Spec == Init /\ [][Next /\ UNCHANGED bars]_<<vars, starts, bars>> /\ Fair

(* ------------------------------------------------ the promises *)

Ended == {"DONE", "EXPIRED", "STOPPED"}
(* This step brings an order, or a cancel, to the venue. *)
Sends == \E i \in Orders : line'[i] /\ ~line[i]
Cancels == \E i \in Orders : cancels'[i] > cancels[i]
(* What the orders of the run filled, and what they may still fill. *)
Worth(i) == IF venue[i] = "open" THEN size[i] ELSE filled[i]

(* EXP-R10: whatever is lost, late or comes again, all orders together are never more than the order. *)
EXP_R10_NEVER_MORE == Sum([i \in Orders |-> Worth(i)], Orders) <= Q

(* EXP-R10: an order goes out only while every result is known or the order is known to be open, and *)
(* the last row tells the truth: what was filled lies between the filled quantity and that with the *)
(* unknown one, and nothing else is open. DONE and EXPIRED leave nothing open and nothing unknown.   *)
EXP_R10_WAITS == [][size' # size => Unknown = {}]_vars
EXP_R10_TOLD ==
  state \in Ended /\ at = "off" =>
    /\ said[1] <= Sum(filled, Orders)
    /\ Sum([i \in Orders |-> Worth(i)], Orders) <= said[1] + said[2]
    /\ state # "STOPPED" => said[2] = 0 /\ \A i \in Orders : venue[i] # "open"
EXP_R10_ENDS == <>(state \in Ended)

(* EXP-R15: after a halt nothing is written at the venue, cancels included. *)
EXP_R15_HALT == [][halt => ~Sends /\ ~Cancels]_vars
(* EXP-R15: after a stop no order goes out, and there is at most one cancel for each open order. *)
EXP_R15_STOP == [][stop /\ at # "off" => ~Sends]_vars
EXP_R15_ONE_CANCEL == \A i \in Orders : cancels[i] <= 1

(* EXP-R16: a run goes by the version of its first row, which never changes. *)
EXP_R16_KEEPS == at \in {"running", "ordered", "taking"} => follows = first
EXP_R16_FIRST_ROW == [][first > 0 => first' = first]_vars
(* EXP-R16: the same id with another profile writes nothing and sends nothing. *)
EXP_R16_OTHER == [][want = "other" => ~Sends /\ ~Cancels /\ size' = size]_vars
(* EXP-R16: a rerun first settles what is open, and only then it goes on. *)
EXP_R16_SETTLES == [][size' # size => \A i \in Undone : sure[i]]_vars

(* ------------------------------------------------ commands that overlap *)

(* All commands are for one order and one profile; another order shares no lock and no run with *)
(* them. A command is there from its first look or lock until it is over.                       *)
Alive == {c \in Commands : sStep[c] \in {"looking", "looked", "locked", "checked", "working"}}
(* held_start: a command with an id is starting until its run has a row. *)
Starting == \E d \in Commands : sNamed[d] /\ sStep[d] \in {"looking", "looked", "locked", "checked"}
Over(c, how) ==
  /\ sStep' = [sStep EXCEPT ![c] = how]
  /\ sOrder' = (IF sOrder = c THEN 0 ELSE sOrder)
  /\ sLock' = [r \in Runs |-> IF sLock[r] = c THEN 0 ELSE sLock[r]]

(* held_order: a command without a parent id takes the lock of the order before it looks, and  *)
(* is turned away while one with an id starts.                                                 *)
SStart(c, named) ==
  /\ sStep[c] = "new" /\ sNamed' = [sNamed EXCEPT ![c] = named]
  /\ sMet' = sMet \cup {{c, d} : d \in Alive}
  /\ IF ~named /\ ((OneOrder /\ sOrder # 0) \/ (SeeStarting /\ Starting))
       THEN sStep' = [sStep EXCEPT ![c] = "refused"] /\ UNCHANGED sOrder
       ELSE /\ sStep' = [sStep EXCEPT ![c] = "looking"]
            /\ sOrder' = (IF ~named /\ OneOrder THEN c ELSE sOrder)
  /\ UNCHANGED <<sRun, sSent, sRows, sLock, sNow>>
  /\ UNCHANGED vars

(* find_started: a named command means p1. Another one goes on with a run that is open (the *)
(* code takes the newest), and else derives an id from the second.                          *)
SLook(c) ==
  /\ sStep[c] = "looking" /\ sStep' = [sStep EXCEPT ![c] = "looked"]
  /\ \E r \in Runs :
       /\ IF sNamed[c] THEN r = 0
          ELSE IF \E o \in Runs : sRows[o] = "open" THEN sRows[r] = "open" ELSE r = sNow
       /\ sRun' = [sRun EXCEPT ![c] = r]
  /\ UNCHANGED <<sNamed, sSent, sMet, sRows, sLock, sOrder, sNow>>
  /\ UNCHANGED vars

(* held_by_one. *)
SLock(c) ==
  /\ sStep[c] = "looked"
  /\ IF sLock[sRun[c]] = 0
       THEN /\ sStep' = [sStep EXCEPT ![c] = "locked"] /\ sLock' = [sLock EXCEPT ![sRun[c]] = c]
            /\ UNCHANGED sOrder
       ELSE Over(c, "refused")
  /\ UNCHANGED <<sNamed, sRun, sSent, sMet, sRows, sNow>>
  /\ UNCHANGED vars

(* refuse_an_ended_run and the second look, both under the lock of the run. *)
SSecond(c) ==
  /\ sStep[c] = "locked"
  /\ IF ~sNamed[c] /\ SkipEnded /\ sRows[sRun[c]] = "ended"
       THEN Over(c, "refused")
       ELSE sStep' = [sStep EXCEPT ![c] = "checked"] /\ UNCHANGED <<sLock, sOrder>>
  /\ UNCHANGED <<sNamed, sRun, sSent, sMet, sRows, sNow>>
  /\ UNCHANGED vars

(* _begin writes the first row after it has read the venue. *)
SBegin(c) ==
  /\ sStep[c] = "checked" /\ sRows[sRun[c]] = "none"
  /\ sRows' = [sRows EXCEPT ![sRun[c]] = "open"] /\ sStep' = [sStep EXCEPT ![c] = "working"]
  /\ UNCHANGED <<sNamed, sRun, sSent, sMet, sLock, sOrder, sNow>>
  /\ UNCHANGED vars

(* _again goes on with the rows that are there. *)
SAgain(c) ==
  /\ sStep[c] = "checked" /\ sRows[sRun[c]] # "none"
  /\ sStep' = [sStep EXCEPT ![c] = "working"]
  /\ UNCHANGED <<sNamed, sRun, sSent, sMet, sRows, sLock, sOrder, sNow>>
  /\ UNCHANGED vars

SSend(c) ==
  /\ sStep[c] = "working" /\ ~sSent[c] /\ sSent' = [sSent EXCEPT ![c] = TRUE]
  /\ UNCHANGED <<sStep, sNamed, sRun, sMet, sRows, sLock, sOrder, sNow>>
  /\ UNCHANGED vars

SEnd(c) ==
  /\ sStep[c] = "working" /\ sRows' = [sRows EXCEPT ![sRun[c]] = "ended"] /\ Over(c, "done")
  /\ UNCHANGED <<sNamed, sRun, sSent, sMet, sNow>>
  /\ UNCHANGED vars

(* The process dies: the kernel frees its locks, and its rows stay. *)
SCrash(c) ==
  /\ c \in Alive /\ Over(c, "dead")
  /\ UNCHANGED <<sNamed, sRun, sSent, sMet, sRows, sNow>>
  /\ UNCHANGED vars

STick ==
  /\ sNow < Seconds /\ sNow' = sNow + 1
  /\ UNCHANGED <<sStep, sNamed, sRun, sSent, sMet, sRows, sLock, sOrder>>
  /\ UNCHANGED vars

StartNext ==
  \/ \E c \in Commands :
       \/ \E named \in BOOLEAN : SStart(c, named)
       \/ SLook(c) \/ SLock(c) \/ SSecond(c) \/ SBegin(c) \/ SAgain(c) \/ SSend(c) \/ SEnd(c)
       \/ SCrash(c)
  \/ STick

StartSpec == Init /\ [][StartNext /\ UNCHANGED bars]_<<vars, starts, bars>>

(* EXP-R18: of the commands without a parent id that are there at the same time, at most one *)
(* makes an order.                                                                          *)
EXP_R18_ONE ==
  \A c, d \in Commands :
    c # d /\ {c, d} \in sMet /\ ~sNamed[c] /\ ~sNamed[d] => ~(sSent[c] /\ sSent[d])

(* EXP-R21: a command without a parent id that is given while one with an id is starting is  *)
(* turned away.                                                                              *)
EXP_R21_TURNED_AWAY ==
  [][\A c \in Commands :
       sStep[c] = "new" /\ sStep'[c] # "new" /\ ~sNamed'[c] /\ Starting => sStep'[c] = "refused"]_starts

(* EXP-R19: a command without a parent id never works a run that has ended. *)
EXP_R19_NO_ENDED ==
  \A c \in Commands : ~sNamed[c] /\ sStep[c] = "working" => sRows[sRun[c]] # "ended"

(* ------------------------------------------------ the runs of a live session over bars *)

(* live_profile_runs.Runs as live_profile_session.SessionRuns drives it, for two symbols of one  *)
(* account. A decision says what each symbol should hold. An account holds or buys, never sells  *)
(* short, so a run that sells makes a position smaller. One action is a decision, a row, a call  *)
(* through a port or a step of the world. A run has at most one order without a result, as       *)
(* EXP-R10 keeps it inside a run, and it may end at any moment that no result is missing.        *)
Side(want, has) == IF want > has THEN "buy" ELSE IF want < has THEN "sell" ELSE "none"
Gap(want, has) == IF want > has THEN want - has ELSE has - want
BarBad == bBad < MaxBad /\ bBad' = bBad + 1

(* SessionRuns.before_bar, the decision and Runs.follow. *)
Decide(want) ==
  /\ bUp /\ ~bStop /\ bNo < Bars
  /\ StandDown => \A s \in Syms : ~bOrders[s].row
  /\ LET turn(s) == Side(want[s], bHas[s])
         goes(s) == bRuns[s].side # "none" /\ (EndTurned => bRuns[s].side = turn(s))
         goal(s) == IF goes(s) THEN bRuns[s].side ELSE turn(s)
         sales == {o \in Syms : goal(o) = "sell"}
         kept(s) ==
           [side |-> bRuns[s].side,
            qty |-> IF Resize THEN bRuns[s].did + Gap(want[s], bHas[s]) ELSE bRuns[s].qty,
            did |-> bRuns[s].did,
            began |-> IF KeepClock THEN bRuns[s].began ELSE 0,
            waits |-> IF goal(s) = "buy" THEN {o \in bRuns[s].waits : goes(o)} ELSE {}]
         fresh(s) ==
           [side |-> turn(s), qty |-> Gap(want[s], bHas[s]), did |-> 0, began |-> 0,
            waits |-> IF turn(s) = "buy" THEN sales ELSE {}]
     IN bRuns' = [s \in Syms |->
          IF goes(s) THEN kept(s) ELSE IF turn(s) = "none" THEN NoRunOf ELSE fresh(s)]
  /\ bNo' = bNo + 1 /\ bWant' = want
  /\ UNCHANGED <<bHas, bOrders, bUp, bHalt, bStop, bBad>>

(* Runs._start: the first rows of a run, once nothing it waits for goes on. *)
BarStart(s) ==
  /\ bUp /\ ~bStop /\ ~bHalt /\ bRuns[s].side # "none" /\ bRuns[s].began = 0
  /\ SmallerFirst => bRuns[s].waits = {}
  /\ bRuns' = [bRuns EXCEPT ![s].began = bNo]
  /\ UNCHANGED <<bNo, bWant, bHas, bOrders, bUp, bHalt, bStop, bBad>>

(* An order of a run: its row and the send. `says` is what the process hears. *)
BarSend(s, q, says, placed) ==
  /\ bUp /\ (HaltStops => ~bHalt) /\ (StopStops => ~bStop)
  /\ bRuns[s].began > 0 /\ ~bOrders[s].row /\ q \in 1..(bRuns[s].qty - bRuns[s].did)
  /\ (says = "sent" => placed) /\ (says = "rejected" => ~placed)
  /\ IF says = "unknown" THEN BarBad ELSE bBad' = bBad
  /\ bOrders' = [bOrders EXCEPT ![s] =
       [row |-> TRUE, side |-> bRuns[s].side, size |-> q, got |-> 0,
        there |-> IF placed THEN "open" ELSE "none", asked |-> 0]]
  /\ UNCHANGED <<bNo, bWant, bHas, bRuns, bUp, bHalt, bStop>>

(* The cancel of an order, marked on disk before it leaves; one that gets lost never lands. *)
BarCancel(s, lands) ==
  /\ bUp /\ (HaltStops => ~bHalt) /\ bOrders[s].row
  /\ bOrders[s].asked < (IF OneCancel THEN 1 ELSE 2)
  /\ IF lands THEN bBad' = bBad ELSE BarBad
  /\ bOrders' = [bOrders EXCEPT ![s] =
       [bOrders[s] EXCEPT !.asked = @ + 1, !.there = IF lands /\ @ = "open" THEN "over" ELSE @]]
  /\ UNCHANGED <<bNo, bWant, bHas, bRuns, bUp, bHalt, bStop>>

(* No run waits for the run of `s` any more. *)
Released(s, runs) == [o \in Syms |-> [runs[o] EXCEPT !.waits = @ \ {s}]]

(* The result is read: nothing of the order can trade any more. A run that gave up is over now. *)
BarSettle(s) ==
  /\ bUp /\ bOrders[s].row /\ bOrders[s].there # "open"
  /\ bRuns' = IF bRuns[s].side = "none" THEN Released(s, bRuns)
               ELSE IF bRuns[s].side = bOrders[s].side
               THEN [bRuns EXCEPT ![s].did = @ + bOrders[s].got] ELSE bRuns
  /\ bOrders' = [bOrders EXCEPT ![s] = NoOrderOf]
  /\ UNCHANGED <<bNo, bWant, bHas, bUp, bHalt, bStop, bBad>>

BarFill(s, q) ==
  /\ bOrders[s].there = "open" /\ q \in 1..(bOrders[s].size - bOrders[s].got)
  /\ bOrders' = [bOrders EXCEPT ![s] =
       [bOrders[s] EXCEPT !.got = @ + q,
                          !.there = IF bOrders[s].got + q = bOrders[s].size THEN "over" ELSE "open"]]
  /\ bHas' = [bHas EXCEPT ![s] = IF bOrders[s].side = "buy" THEN @ + q ELSE @ - q]
  /\ UNCHANGED <<bNo, bWant, bRuns, bUp, bHalt, bStop, bBad>>

(* An order ends by itself: the rest of one that crossed, or one that the venue expires. *)
BarLapse(s) ==
  /\ bOrders[s].there = "open" /\ bOrders' = [bOrders EXCEPT ![s].there = "over"]
  /\ UNCHANGED <<bNo, bWant, bHas, bRuns, bUp, bHalt, bStop, bBad>>

(* ProfileRun._finish: filled, over or not wanted. _give_up and _halt end a run while a result *)
(* is missing: the runs that wait for it go on waiting until that is read.                     *)
BarEnd(s) ==
  /\ bUp /\ bRuns[s].side # "none"
  /\ bRuns' = LET gone == [bRuns EXCEPT ![s] = NoRunOf]
              IN IF bOrders[s].row THEN gone ELSE Released(s, gone)
  /\ UNCHANGED <<bNo, bWant, bHas, bOrders, bUp, bHalt, bStop, bBad>>

(* The process dies, and another one comes back: it ends the runs of the dead one. *)
BarCrash ==
  /\ bUp /\ BarBad /\ bUp' = FALSE /\ bRuns' = [s \in Syms |-> NoRunOf]
  /\ UNCHANGED <<bNo, bWant, bHas, bOrders, bHalt, bStop>>
BarBack ==
  /\ ~bUp /\ bUp' = TRUE /\ bStop' = FALSE
  /\ UNCHANGED <<bNo, bWant, bHas, bRuns, bOrders, bHalt, bBad>>
BarHalt ==
  /\ ~bHalt /\ BarBad /\ bHalt' = TRUE
  /\ UNCHANGED <<bNo, bWant, bHas, bRuns, bOrders, bUp, bStop>>
(* The session is told to end: it takes back what is open and sends nothing. *)
BarStop ==
  /\ bUp /\ ~bStop /\ BarBad /\ bStop' = TRUE
  /\ UNCHANGED <<bNo, bWant, bHas, bRuns, bOrders, bUp, bHalt>>

BarNext ==
  \/ \E want \in [Syms -> 0..Q] : Decide(want)
  \/ \E s \in Syms :
       \/ BarStart(s)
       \/ \E q \in 1..Q, says \in {"sent", "rejected", "unknown"}, placed \in BOOLEAN : BarSend(s, q, says, placed)
       \/ \E lands \in BOOLEAN : BarCancel(s, lands)
       \/ BarSettle(s)
       \/ \E q \in 1..Q : BarFill(s, q)
       \/ BarLapse(s) \/ BarEnd(s)
  \/ BarCrash \/ BarBack \/ BarHalt \/ BarStop

BarInit == StartInit /\ RunInit /\ \E has \in [Syms -> 0..Q] : BarBegins(has)
BarSpec == BarInit /\ [][BarNext /\ UNCHANGED <<vars, starts>>]_<<vars, starts, bars>>

(* A step that brings an order or a cancel to the venue. *)
BarSends == \E s \in Syms : bOrders'[s].row /\ ~bOrders[s].row
BarCancels == \E s \in Syms : bOrders'[s].asked > bOrders[s].asked

(* EXP-R13: nothing of a run is open, and no result is missing, when a bar is decided. *)
EXP_R13_NOTHING_OPEN ==
  [][bNo' # bNo => \A s \in Syms : ~bOrders[s].row /\ bOrders[s].there # "open"]_bars
(* EXP-R13: no order takes a holding past what the last decision wants. *)
EXP_R13_NEVER_PAST ==
  \A s \in Syms :
    bOrders[s].there = "open" =>
      IF bOrders[s].side = "buy" THEN bHas[s] + (bOrders[s].size - bOrders[s].got) <= bWant[s]
      ELSE bHas[s] - (bOrders[s].size - bOrders[s].got) >= bWant[s]
(* EXP-R13: a run that goes on keeps the bar that its first row was written at. *)
EXP_R13_SAME_CLOCK ==
  [][bNo' # bNo => \A s \in Syms :
       bRuns[s].began > 0 /\ Side(bWant'[s], bHas[s]) = bRuns[s].side => bRuns'[s].began = bRuns[s].began]_bars
(* EXP-R13: any other decision ends the run. *)
EXP_R13_OTHER_ENDS ==
  [][bNo' # bNo => \A s \in Syms : bRuns'[s].side \in {"none", Side(bWant'[s], bHas[s])}]_bars
(* EXP-R13: a purchase begins only when the sales that were there when it was wanted have ended. *)
EXP_R13_SALES_FIRST ==
  [][\A s \in Syms : bRuns[s].began = 0 /\ bRuns'[s].began > 0 => bRuns[s].waits = {}]_bars
(* EXP-R13: after a halt nothing is written, and after a stop no order goes out. *)
EXP_R13_HALT == [][bHalt => ~BarSends /\ ~BarCancels]_bars
EXP_R13_STOP == [][bStop => ~BarSends]_bars
EXP_R13_ONE_CANCEL == \A s \in Syms : bOrders[s].asked <= 1
=============================================================================
