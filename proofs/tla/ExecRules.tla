----------------------------- MODULE ExecRules -----------------------------
(* What a run of a parent order promises: rules EXE-R1, EXE-R2 and EXE-R9 to  *)
(* EXE-R11 of logic.json, from Spec 35 sections 6, 7, 10 and 11. Statements   *)
(* only.                                                                      *)
EXTENDS Exec

Asks(i) == asked'[i] > asked[i]          \* this step hands child i to the service
Cancels(i) == cancels'[i] > cancels[i]   \* this step asks the service to cancel child i
Ended == {"DONE", "EXPIRED", "STOPPED"}

(* EXE-R1: the plan row is on disk before any child is sent. It is whole and it is the plan of *)
(* this parent: another content or a torn line sends nothing.                                  *)
EXE_R1_PLAN_FIRST == [][\A i \in Slices : Asks(i) => disk = want /\ ~torn]_vars

(* EXE-R1: however often the run dies and starts again, a child is one order. *)
EXE_R1_ONCE == \A i \in Slices : orders[i] <= 1

(* EXE-R1: a child that was sent answers `duplicate`. Only a refusal of the service, which sends *)
(* nothing, may come before that answer.                                                         *)
Repeats == \A i \in Slices : Asks(i) /\ known[i] = "acked" =>
             answer' \in {"duplicate", "halted", "cap", "error"}
EXE_R1_DUPLICATE == [][Repeats]_vars

(* EXE-R1: a rerun sends the children that are missing. It cannot when the window is over, when *)
(* a line of the journal is torn, when the plan is another parent's, or when nobody knows       *)
(* whether an order reached the venue. An attempt that was refused a child, or whose algorithm  *)
(* finished early, waits for its orders until the window ends.                                  *)
Short == at = "closing" /\ (next < N \/ \E i \in Slices : asked[i] = 1 /\ orders[i] = 0)
EachSent ==
  \/ \A i \in Slices : orders[i] = 1
  \/ over \/ torn \/ disk = "b"
  \/ \E i \in Slices : known[i] = "unknown"
  \/ Short
EXE_R1_EACH_SENT == <>EachSent

(* EXE-R9: EXE-R1 for the algorithms whose child price the plan fixes. *)
EXE_R9_DUPLICATE == [][byPlan => Repeats]_vars
EXE_R9_EACH_SENT == <>(byPlan => EachSent)

(* EXE-R2: DONE, EXPIRED and STOPPED are never left, and nothing is written at the venue in them. *)
(* Only a new process, which begins a new attempt, takes the parent up again.                     *)
EXE_R2_FINAL ==
  [][(state \in Ended) =>
       /\ \A i \in Slices : ~Asks(i) /\ ~Cancels(i)
       /\ state' # state => state' = "PLANNED" /\ at # "off"]_vars

(* EXE-R2: after CONNECTOR_HALTED, and after a venue error, this attempt asks the service for *)
(* nothing more: no submit, no retry, no cancel. It ends STOPPED.                             *)
EXE_R2_QUIET ==
  [][(answer \in {"halted", "error", "other"}) =>
       /\ \A i \in Slices : ~Asks(i) /\ ~Cancels(i)
       /\ state' # state => state' = "STOPPED" \/ at \in {"reading", "planned"}]_vars

(* EXE-R2: an attempt hands a child to the service once: no answer makes it try again. *)
EXE_R2_NO_RETRY == \A i \in Slices : asked[i] <= 1

(* EXE-R2: a cap refusal skips that slice only. The run goes on, and a later child is not larger *)
(* than its plan.                                                                                *)
EXE_R2_SKIPS_ONE == [][answer = "cap" /\ at = "answered" => state' = state]_vars
EXE_R2_SAME_QTY == \A i \in Slices : units[i] <= orders[i]

(* EXE-R10: when a child is handed to the connector service, the window has not ended. *)
EXE_R10_IN_TIME == [][at # "handed" /\ at' = "handed" => ~over]_vars

(* EXE-R10: from the window end on nothing else is written at the venue than an order that was *)
(* handed over before, and cancels of the open children of this parent.                        *)
EXE_R10_ONLY_CANCELS ==
  [][over => \A i \in Slices : (Asks(i) => at = "handed") /\ (Cancels(i) => own[i] /\ orders[i] > 0)]_vars

(* EXE-R11: the filled quantity of a report is that of all children of the parent, whichever    *)
(* attempt sent them. DONE says that it is the whole quantity.                                   *)
Filled == {i \in Slices : filled[i]}
EXE_R11_FILLED ==
  [][/\ said' # said /\ said' # -1 => said' = Cardinality(Filled)
     /\ state' # state /\ state' = "DONE" => Filled = Slices]_vars

(* EXE-R11: a run that ends after the window with no halt or venue error leaves none of them     *)
(* resting. One that waits for its orders ends then, so DONE and EXPIRED leave none at any time.  *)
(* What else stops a run is a refusal of the algorithm, and only before the window's end.         *)
EXE_R11_NONE_RESTS ==
  [][/\ state' # state /\ state' \in {"DONE", "EXPIRED"} /\ look # "halted" =>
          \A i \in Slices : orders[i] > 0 => filled[i] \/ gone[i]
     /\ at = "pricing" /\ at' = "stopping" => ~over]_vars
=============================================================================
