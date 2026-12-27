------------------------------- MODULE Send -------------------------------
(* The model of connectors/service.py `submit`, send_journal.py and the lock *)
(* of the account: processes on one home that hand orders to one venue. One  *)
(* action is one read or write of a file or one request, so a process can    *)
(* die, the power can go and a person can halt the account between any two.  *)
(* Not part of it: the caps and the other guards, which only refuse.         *)
EXTENDS Integers, FiniteSets

CONSTANTS
  Ids,          \* client order ids 1..Ids
  Procs,        \* processes 1..Procs
  MaxBad,       \* how many bad things may happen: a death, a power cut, a failed write, an error of the venue
  MaxHalts,     \* how often a person halts the account
  (* The protections. TRUE is the code; a rule must break when its own is off. *)
  JournalFirst, \* SendJournal.reserve: the line is on disk before connector.submit runs
  FolderAlways, \* SendJournal.reserve syncs the folder every time; FALSE: only for the first line of the file
  RecheckHalt,  \* ConnectorService._recheck_at_send reads the halt file again
  AccountLock   \* ConnectorService._account_lock keeps other processes out

VARIABLES
  (* files *)
  line,         \* id -> its line in the send journal: none, written, synced
  torn,         \* the journal ends in a cut line
  named,        \* the folder of the journal was synced: a power cut leaves the file its name
  away,         \* somebody deleted the journal; `line` is the copy that brings it back
  row,          \* id -> what the order audit holds of its send: none, acked, error
  halted,       \* the halt file is there
  (* the venue *)
  sent,         \* id -> how often it was handed to the venue
  late,         \* sends since the halt file was written
  (* the processes *)
  lock,         \* who holds the lock of the account; 0 is nobody
  at,           \* process -> where its submit is
  id,           \* process -> the id it submits
  said,         \* process -> the answer of its last submit
  past,         \* the processes that had passed their last read of the halt file when it was written
  bad, halts    \* how many so far

journal == <<line, torn, named, away>>
files == <<journal, row>>
people == <<halted, late, past, halts>>
vars == <<files, people, sent, lock, at, id, said, bad>>

P == 1..Procs
O == 1..Ids
Inside == {"locked", "open", "guarded", "cleared", "free", "written", "synced", "filed", "sent", "over"}
Past == {"cleared", "free", "written", "synced", "filed"}   \* after the last read of the halt file, before the send
Bad == bad < MaxBad /\ bad' = bad + 1
Go(p, to) == at' = [at EXCEPT ![p] = to]
Say(p, what) == said' = [said EXCEPT ![p] = what]
Holds(o) == line[o] # "none" /\ ~away                 \* the journal has a line of the id
Known(o) == Holds(o) \/ row[o] # "none"               \* what _holdings reads: the journal and the audit
Shown == \E o \in O : row[o] # "none"                 \* the audit shows a send
Nothing == away \/ \A o \in O : line[o] = "none"      \* the journal is missing or empty

Init ==
  /\ line = [o \in O |-> "none"] /\ torn = FALSE /\ named = FALSE /\ away = FALSE /\ row = [o \in O |-> "none"]
  /\ halted = FALSE /\ late = 0 /\ past = {} /\ halts = 0
  /\ sent = [o \in O |-> 0] /\ lock = 0
  /\ at = [p \in P |-> "idle"] /\ id = [p \in P |-> 1] /\ said = [p \in P |-> "nothing"]
  /\ bad = 0

(* submit is called: a new order, a repeat, or the same one after a comeback. *)
Ask(p, o) ==
  /\ at[p] = "idle" /\ Go(p, "waiting") /\ Say(p, "nothing")
  /\ id' = [id EXCEPT ![p] = o]
  /\ UNCHANGED <<files, people, sent, lock, bad>>

(* _account_lock *)
Take(p) ==
  /\ at[p] = "waiting" /\ (AccountLock => lock = 0)
  /\ lock' = p /\ Go(p, "locked")
  /\ UNCHANGED <<files, people, sent, id, said, bad>>

(* _account_lock: the wait is over 30 s. The lock was taken at its last try, and may be free since. *)
GiveUp(p) ==
  /\ at[p] \in {"waiting", "late"}
  /\ Go(p, "idle") /\ Say(p, "busy")
  /\ UNCHANGED <<files, people, sent, lock, id, bad>>

(* _account_lock: it got the lock after more than 30 s and gives it back. *)
Late(p) ==
  /\ at[p] = "locked" /\ Go(p, "late")
  /\ lock' = (IF lock = p THEN 0 ELSE lock)
  /\ UNCHANGED <<files, people, sent, id, said, bad>>

(* _submit_locked: the first read of the halt file. *)
FirstLook(p) ==
  /\ at[p] = "locked"
  /\ IF halted THEN Go(p, "over") /\ Say(p, "halted") ELSE Go(p, "open") /\ UNCHANGED said
  /\ UNCHANGED <<files, people, sent, lock, id, bad>>

(* _check_caps reads the journal, after the venue was asked for the session, the instrument and the touch. *)
Count(p) ==
  /\ at[p] = "open"
  /\ IF torn THEN Go(p, "over") /\ Say(p, "journal") ELSE Go(p, "guarded") /\ UNCHANGED said
  /\ UNCHANGED <<files, people, sent, lock, id, bad>>

(* _recheck_at_send: the last read of the halt file. *)
LastLook(p) ==
  /\ at[p] = "guarded"
  /\ IF RecheckHalt /\ halted THEN Go(p, "over") /\ Say(p, "halted") ELSE Go(p, "cleared") /\ UNCHANGED said
  /\ UNCHANGED <<files, people, sent, lock, id, bad>>

(* _reserve: an id that the journal or the audit holds is answered. `other` is another order under it. *)
(* SendJournal._require_journal: a missing journal of an account that has sent before is not begun again. *)
Read(p, other) ==
  /\ at[p] = "cleared"
  /\ IF torn THEN Go(p, "over") /\ Say(p, "journal")
     ELSE IF Known(id[p]) THEN Go(p, "over") /\ Say(p, IF other THEN "other" ELSE IF row[id[p]] = "acked" THEN "duplicate" ELSE "unknown")
     ELSE IF Nothing /\ Shown THEN Go(p, "over") /\ Say(p, "missing")
     ELSE Go(p, "free") /\ UNCHANGED said
  /\ UNCHANGED <<files, people, sent, lock, id, bad>>

(* SendJournal.reserve: the line, fsync of the file, fsync of its folder. *)
Write(p) ==
  /\ at[p] = "free" /\ Go(p, "written")
  /\ line' = [line EXCEPT ![id[p]] = "written"]
  /\ UNCHANGED <<torn, named, away, row, people, sent, lock, id, said, bad>>

Sync(p) ==
  /\ at[p] = "written"
  /\ Go(p, IF FolderAlways \/ \A o \in O \ {id[p]} : line[o] = "none" THEN "synced" ELSE "filed")
  /\ line' = [o \in O |-> IF line[o] = "written" THEN "synced" ELSE line[o]]
  /\ UNCHANGED <<torn, named, away, row, people, sent, lock, id, said, bad>>

Folder(p) ==
  /\ at[p] = "synced" /\ Go(p, "filed")
  /\ named' = TRUE
  /\ UNCHANGED <<line, torn, away, row, people, sent, lock, id, said, bad>>

SyncFails(p) ==
  /\ at[p] \in {"written", "synced"} /\ Bad /\ Go(p, "over") /\ Say(p, "journal")
  /\ UNCHANGED <<files, people, sent, lock, id>>

(* connector.submit: the point of no return. *)
Submit(p) ==
  /\ at[p] = "filed" \/ (~JournalFirst /\ at[p] = "free")
  /\ sent' = [sent EXCEPT ![id[p]] = IF @ < 2 THEN @ + 1 ELSE @]   \* a third time is no worse
  /\ late' = (IF halted /\ late < 2 THEN late + 1 ELSE late)
  /\ Go(p, "sent")
  /\ UNCHANGED <<files, halted, past, halts, lock, id, said, bad>>

(* OrderAudit.write: the venue took the order, or its answer is an error: refused, or nobody knows. *)
Answer(p, what) ==
  /\ at[p] = "sent" /\ Go(p, "over") /\ Say(p, what)
  /\ IF what = "error" THEN Bad ELSE UNCHANGED bad
  /\ row' = [row EXCEPT ![id[p]] = what]
  /\ line' = (IF JournalFirst THEN line ELSE [line EXCEPT ![id[p]] = "synced"])
  /\ UNCHANGED <<torn, named, away, people, sent, lock, id>>

(* The lock is let go when the row is written. *)
Leave(p) ==
  /\ at[p] = "over" /\ Go(p, "idle")
  /\ lock' = (IF lock = p THEN 0 ELSE lock)
  /\ UNCHANGED <<files, people, sent, id, said, bad>>

(* SIGKILL: what was written stays, and the system frees the lock. Within the write a part of the line stays. *)
Crash(p, cut) ==
  /\ at[p] # "idle" /\ Bad
  /\ cut => at[p] = "free"
  /\ torn' = (torn \/ cut)
  /\ Go(p, "idle") /\ Say(p, "died")
  /\ lock' = (IF lock = p THEN 0 ELSE lock)
  /\ UNCHANGED <<line, named, away, row, people, sent, id>>

(* Every process dies. What was not synced may be gone: lines, the end of a line, the whole journal when *)
(* its folder was not synced, and rows of the audit, which nothing syncs. `left` are the rows that stay. *)
PowerCut(lost, half, left) ==
  /\ Bad
  /\ lost => ~away
  /\ half => lost /\ named /\ ~torn /\ \E o \in O : line[o] = "written"
  /\ line' = [o \in O |-> IF lost /\ (line[o] = "written" \/ ~named) THEN "none" ELSE line[o]]
  /\ torn' = (IF lost THEN half ELSE torn)
  /\ named' = (named /\ (lost => \E o \in O : line'[o] # "none"))
  /\ row' = [o \in O |-> IF lost /\ o \notin left THEN "none" ELSE row[o]]
  /\ at' = [p \in P |-> "idle"] /\ lock' = 0
  /\ said' = [p \in P |-> IF at[p] = "idle" THEN said[p] ELSE "died"]
  /\ UNCHANGED <<away, people, sent, id>>

(* A person cuts the partial line off the journal, while nothing is sent. *)
Repair ==
  /\ torn /\ lock = 0
  /\ torn' = FALSE /\ named' = TRUE
  /\ line' = [o \in O |-> IF line[o] = "written" THEN "synced" ELSE line[o]]
  /\ UNCHANGED <<away, row, people, sent, lock, at, id, said, bad>>

(* Somebody deletes the journal of an account whose audit shows each send, and may bring it back. *)
Delete ==
  /\ Bad /\ lock = 0 /\ ~away /\ ~torn /\ Shown /\ ~Nothing
  /\ \A o \in O : sent[o] > 0 => row[o] # "none"
  /\ away' = TRUE
  /\ UNCHANGED <<line, torn, named, row, people, sent, lock, at, id, said>>

Restore ==
  /\ away /\ away' = FALSE /\ named' = TRUE
  /\ line' = [o \in O |-> IF line[o] = "written" THEN "synced" ELSE line[o]]
  /\ UNCHANGED <<torn, row, people, sent, lock, at, id, said, bad>>

(* ConnectorService.halt writes the halt file without the lock, resume removes it. *)
Halt ==
  /\ ~halted /\ halts < MaxHalts /\ halts' = halts + 1
  /\ halted' = TRUE /\ late' = 0 /\ past' = {p \in P : at[p] \in Past}
  /\ UNCHANGED <<files, sent, lock, at, id, said, bad>>

Resume ==
  /\ halted /\ halted' = FALSE /\ late' = 0 /\ past' = {}
  /\ UNCHANGED <<files, halts, sent, lock, at, id, said, bad>>

(* What a healthy process does by itself. *)
Step(p) ==
  \/ Take(p) \/ FirstLook(p) \/ Count(p) \/ LastLook(p) \/ Read(p, FALSE) \/ Write(p) \/ Sync(p) \/ Folder(p) \/ Submit(p)
  \/ Answer(p, "acked") \/ Leave(p)

Next ==
  \/ Halt \/ Resume
  \/ Repair \/ Delete \/ Restore
  \/ \E lost, half \in BOOLEAN, left \in SUBSET O : (lost \/ left = O) /\ PowerCut(lost, half, left)
  \/ \E p \in P :
       \/ Step(p) \/ GiveUp(p) \/ Late(p) \/ Read(p, TRUE) \/ SyncFails(p) \/ Answer(p, "error")
       \/ \E o \in O : Ask(p, o)
       \/ \E cut \in BOOLEAN : Crash(p, cut)

(* A healthy process goes on, and one that waits for the lock gets it or gives up. *)
Spec == Init /\ [][Next]_vars /\ \A p \in P : WF_vars(Step(p) \/ GiveUp(p))

(* ---- What a submit promises: SEND-R1 to SEND-R3 of logic.json, from Spec 33 decision D8 and section 5.6 ---- *)

Told(p, what) == said'[p] = what /\ said[p] # what
Sends(p) == at'[p] = "sent" /\ at[p] # "sent"

(* SEND-R1: an id the journal holds is never handed to the connector again. *)
SEND_R1_ONCE == \A o \in O : sent[o] <= 1

(* SEND-R1: the line is on disk before the order leaves, and a torn journal sends nothing. *)
SEND_R1_LINE_FIRST == [][\A p \in P : Sends(p) => line[id[p]] = "synced" /\ named /\ ~torn /\ ~away]_vars

(* SEND-R1: a repeat gets the first answer; with no answer of the venue it is `ORDER_UNKNOWN`. *)
SEND_R1_ANSWERS ==
  [][\A p \in P :
       /\ Told(p, "duplicate") => row[id[p]] = "acked"
       /\ Told(p, "unknown") => Known(id[p]) /\ row[id[p]] # "acked"
       /\ Told(p, "acked") => sent[id[p]] = 1]_vars

(* SEND-R1, the other half: a new id that nothing refuses goes out, or its process died. *)
SEND_R1_GOES_OUT == \A p \in P : [](at[p] = "free" => <>(at[p] \in {"sent", "idle"} \/ said[p] = "journal"))
SEND_R1_ENDS == \A p \in P : [](at[p] = "waiting" => <>(at[p] = "idle"))

(* SEND-R2: after the halt file is written only a submit that had passed its last read goes out ... *)
SEND_R2_ONLY_PAST_THE_READ == [][\A p \in P : Sends(p) /\ halted => p \in past]_vars
(* ... and that is one at most. *)
SEND_R2_ONE_AT_MOST == late <= 1
(* SEND-R2: only a halted account answers `CONNECTOR_HALTED`. *)
SEND_R2_FOR_A_REASON == [][\A p \in P : Told(p, "halted") => halted]_vars

(* SEND-R3: one process at a time is between its first read and the row of its answer. *)
SEND_R3_ONE_AT_A_TIME == Cardinality({p \in P : at[p] \in Inside}) <= 1
(* SEND-R3: a submit that gave up waiting has sent nothing. *)
SEND_R3_BUSY_SENDS_NOTHING == [][\A p \in P : Told(p, "busy") => at[p] \in {"waiting", "late"} /\ sent' = sent /\ line' = line]_vars
=============================================================================
