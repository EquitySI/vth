---------------------------- MODULE LiveComeback ----------------------------
(* The model of services/live_supervisor.py beside services/live_process.py:  *)
(* a server that starts the process of a session again, processes that take   *)
(* the runner lock and look at the request, and a person who asks for a stop. *)
(* One action is one write of a file or one look at one, so a server or a     *)
(* process can die between any two. The pauses are not counted: a start may   *)
(* come at any moment after its crash. What a process does with its bars is   *)
(* LiveSession.tla.                                                           *)
EXTENDS Integers, FiniteSets

CONSTANTS
  P,            \* processes; the first one is that of `live start`
  Limit,        \* the crash within an hour that ends the session
  MaxBad,       \* how many bad things may happen: a death of a process or of a server
  (* The protections. TRUE is the code; a rule must break when its own are off. *)
  CountCrashes, \* LiveSupervisor._bring_back: a session that crashed too often is over
  AskAgain,     \* _Runner._asked: the process reads the request again once it holds the lock
  LookToSend    \* _Runner._before_send: and right before each order

VARIABLES
  (* files *)
  wanted,       \* the request says that the session should run
  crashes,      \* the crashes in the request
  noted,        \* a start is noted for the last crash
  named,        \* the process that the note names, 0: none
  (* the server *)
  server,       \* off, idle, seen (it read the request), noted, started
  (* the processes: none, new, locked, running, sending, gone *)
  at,
  sent,         \* process -> how many orders left it
  bad,          \* bad things so far
  (* what really happened, for the rules *)
  dead,         \* deaths of the last hour
  hour,         \* an hour went by since the last crash that was counted
  stopped,      \* `live stop` has answered
  onway         \* the processes that had made their last look before that

request == <<wanted, crashes>>
note == <<noted, named>>
ghosts == <<dead, hour, stopped, onway>>
vars == <<request, note, server, at, sent, bad, ghosts>>

Processes == 1..P
Bad == bad < MaxBad /\ bad' = bad + 1
Holds(p) == at[p] \in {"locked", "running", "sending"}
Held == \E p \in Processes : Holds(p)
Next1 == Cardinality({p \in Processes : at[p] # "none"}) + 1
(* The process that this server, or the one before it, knows to be on its way. *)
ComesUp == named # 0 /\ at[named] \notin {"none", "gone"}

Init ==
  /\ wanted = TRUE /\ crashes = 0 /\ noted = FALSE /\ named = 0 /\ server = "off"
  /\ at = [p \in Processes |-> IF p = 1 THEN "new" ELSE "none"]
  /\ sent = [p \in Processes |-> 0] /\ bad = 0
  /\ dead = 0 /\ hour = FALSE /\ stopped = FALSE /\ onway = {}

(* ---- the server ---- *)
ServerStarts ==
  /\ server = "off" /\ server' = "idle"
  /\ UNCHANGED <<request, note, at, sent, bad, ghosts>>

ServerDies ==
  /\ server # "off" /\ server' = "off" /\ Bad
  /\ UNCHANGED <<request, note, at, sent, ghosts>>

(* `live start` holds the start lock until its own process runs. *)
Sees ==
  /\ server \in {"idle", "seen"} /\ wanted /\ ~Held /\ at[1] # "new"
  /\ server' = "seen"
  /\ UNCHANGED <<request, note, at, sent, bad, ghosts>>

(* A process runs that no note knows of: the server before this one was killed as it started it. *)
NotesRunner ==
  /\ server = "idle" /\ wanted /\ Held /\ crashes > 0 /\ ~noted
  /\ noted' = TRUE /\ named' = 0
  /\ UNCHANGED <<request, server, at, sent, bad, ghosts>>

(* What it saw led to nothing: a process comes up, the pause runs, or the request changed. *)
Leaves ==
  /\ server = "seen" /\ server' = "idle"
  /\ UNCHANGED <<request, note, at, sent, bad, ghosts>>

(* Want.crashed looks at the request again, under its lock. Crashes older than an hour go. The server *)
(* then goes on with what it wrote. *)
Count ==
  /\ server = "seen" /\ wanted /\ ~ComesUp /\ (noted \/ crashes = 0)
  /\ UNCHANGED server /\ noted' = FALSE /\ named' = 0
  /\ crashes' = (IF hour THEN 1 ELSE crashes + 1) /\ hour' = FALSE
  /\ UNCHANGED <<wanted, at, sent, bad, dead, stopped, onway>>

GivesUp ==
  /\ server = "seen" /\ wanted /\ CountCrashes /\ ~noted /\ crashes >= Limit
  /\ server' = "idle" /\ wanted' = FALSE
  /\ UNCHANGED <<crashes, note, at, sent, bad, ghosts>>

(* The note is on disk before the process is there. *)
Try ==
  /\ server = "seen" /\ ~noted /\ crashes > 0 /\ (CountCrashes => crashes < Limit)
  /\ server' = "noted" /\ noted' = TRUE /\ named' = 0
  /\ UNCHANGED <<request, at, sent, bad, ghosts>>

Spawn(p) ==
  /\ server = "noted" /\ p = Next1
  /\ server' = "started" /\ at' = [at EXCEPT ![p] = "new"]
  /\ UNCHANGED <<request, note, sent, bad, ghosts>>

Name(p) ==
  /\ server = "started" /\ p = Next1 - 1
  /\ server' = "idle" /\ named' = p
  /\ UNCHANGED <<request, noted, at, sent, bad, ghosts>>

(* ---- a process ---- *)
TakesLock(p) ==
  /\ at[p] = "new" /\ ~Held
  /\ at' = [at EXCEPT ![p] = IF p = 1 \/ ~AskAgain THEN "running" ELSE "locked"]
  /\ UNCHANGED <<request, note, server, sent, bad, ghosts>>

Asks(p, good) ==
  /\ at[p] = "locked" /\ good = wanted
  /\ at' = [at EXCEPT ![p] = IF good THEN "running" ELSE "gone"]
  /\ UNCHANGED <<request, note, server, sent, bad, ghosts>>

(* A look that finds a stop: the order stays here, and the process leaves later. *)
Looks(p, good) ==
  /\ at[p] \in {"running", "sending"} /\ good = (LookToSend => wanted)
  /\ at' = [at EXCEPT ![p] = IF good THEN "sending" ELSE "running"]
  /\ UNCHANGED <<request, note, server, sent, bad, ghosts>>

Sends(p) ==
  /\ at[p] = "sending" /\ at' = [at EXCEPT ![p] = "running"]
  /\ sent' = [sent EXCEPT ![p] = IF @ < 2 THEN @ + 1 ELSE @]
  /\ onway' = onway \ {p}
  /\ UNCHANGED <<request, note, server, bad, dead, hour, stopped>>

(* It finds another runner, or its request is over. *)
Ends(p) ==
  /\ \/ at[p] = "new" /\ (Held \/ ~wanted)
     \/ at[p] \in {"running", "sending"} /\ ~wanted
     \/ at[p] = "gone"
  /\ at' = [at EXCEPT ![p] = "gone"]
  /\ UNCHANGED <<request, note, server, sent, bad, ghosts>>

(* A crash, or a signal: the request goes on saying `running`. *)
Dies(p) ==
  /\ at[p] \in {"new", "locked", "running", "sending"} /\ Bad
  /\ p # 1 \/ at[p] # "new"      \* then `live start` itself clears the request
  /\ at' = [at EXCEPT ![p] = "gone"] /\ dead' = dead + 1
  /\ UNCHANGED <<request, note, server, sent, hour, stopped, onway>>

(* ---- the world ---- *)
(* A process takes the lock or is gone within a minute, a server does not stay at one look, and it *)
(* notes a runner within seconds. *)
HourPasses ==
  /\ dead > 0 /\ dead' = 0 /\ hour' = TRUE
  /\ server \in {"off", "idle"} /\ \A p \in Processes : at[p] # "new"
  /\ Held /\ crashes > 0 => noted
  /\ UNCHANGED <<request, note, server, at, sent, bad, stopped, onway>>

Stop ==
  /\ ~stopped /\ stopped' = TRUE /\ wanted' = FALSE
  /\ onway' = {p \in Processes : at[p] = "sending"}
  /\ UNCHANGED <<crashes, note, server, at, sent, bad, dead, hour>>

Next ==
  \/ ServerStarts \/ ServerDies \/ Sees \/ Leaves \/ Count \/ GivesUp \/ Try
  \/ NotesRunner \/ HourPasses \/ Stop
  \/ \E p \in Processes :
       \/ Spawn(p) \/ Name(p) \/ TakesLock(p) \/ Sends(p) \/ Ends(p) \/ Dies(p)
       \/ \E good \in BOOLEAN : Asks(p, good) \/ Looks(p, good)

(* A server that is there works, a process that lives goes on, and somebody starts the server. *)
Spec ==
  /\ Init /\ [][Next]_vars
  /\ WF_vars(ServerStarts) /\ WF_vars(Sees /\ server = "idle")
  /\ SF_vars(Count) /\ SF_vars(GivesUp) /\ SF_vars(Try)
  /\ \A p \in Processes :
       /\ WF_vars(Spawn(p)) /\ WF_vars(Name(p)) /\ WF_vars(TakesLock(p))
       /\ WF_vars(\E good \in BOOLEAN : Asks(p, good))
       /\ WF_vars(Ends(p) /\ at[p] # "gone")

(* ---- The promises: LIV-R17 and LIV-R18 of logic.json, from Spec 33 section 14.9 ---- *)

(* LIV-R17: no process is started after the 5th crash within an hour, *)
LIV_R17_FEWER_CRASHES ==
  [][\A p \in Processes : at[p] = "none" /\ at'[p] = "new" => dead < Limit]_vars

(* and one that was started goes on with the session only while the request says `running`. *)
LIV_R17_WHILE_WANTED ==
  [][\A p \in Processes \ {1} :
       at[p] \in {"new", "locked"} /\ at'[p] = "running" => wanted]_vars

(* It does come back: a session that nobody holds gets its runner, or it is over. *)
LIV_R17_COMES_BACK == [](wanted /\ ~Held => <>(Held \/ ~wanted))

(* LIV-R18: once `live stop` has answered, no order leaves but one whose last look came before. *)
LIV_R18_STOP_WINS ==
  [][stopped => \A p \in Processes : sent'[p] > sent[p] => p \in onway]_vars
=============================================================================
