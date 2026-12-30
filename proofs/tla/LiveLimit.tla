----------------------------- MODULE LiveLimit -----------------------------
(* The model of services/live_orders.py: the session of LiveSession.tla on a *)
(* venue where an order rests until it is filled or cancelled. Before a bar  *)
(* is claimed the process looks at the open orders and cancels each of its   *)
(* own once. One action is one write of a file or one request, so the        *)
(* process can die between any two. The price of an order is not part of it. *)
EXTENDS LiveSession

CONSTANTS
  (* The protections. TRUE is the code; the rule must break when one is off. *)
  ClearFirst,   \* _Runner._bar: no bar is claimed before a look found no open order
  MarkFirst     \* live_orders._cancel: the mark is in the state file before the cancel leaves

VARIABLES
  (* the venue *)
  rests,        \* order -> it is open
  (* the state file *)
  marked,       \* order -> the session cancelled it, or was about to
  cancels,      \* order -> how often a cancel of it left
  (* the process *)
  step,         \* before a claim: none, clear, open, marked, left, unsent
  left,         \* the open orders that it found and has not cancelled yet
  one,          \* the order of the cancel that is under way
  unsure        \* a cancel got no clear answer: this bar is not decided

own == <<step, left, one, unsure>>
extra == <<rests, marked, cancels, own>>
lvars == <<vars, extra>>
Nobody == <<0, 0>>

LInit ==
  /\ Init
  /\ rests = [o \in Orders |-> FALSE] /\ marked = [o \in Orders |-> FALSE]
  /\ cancels = [o \in Orders |-> 0]
  /\ step = "none" /\ left = {} /\ one = Nobody /\ unsure = FALSE

Forget == step' = "none" /\ left' = {} /\ one' = Nobody /\ unsure' = FALSE

(* What the session of LiveSession.tla does beside its orders and its claims. *)
Same ==
  /\ \/ BarCloses \/ Mark \/ ReadFails \/ Decide \/ DecideFails \/ Reserve \/ Acked \/ Done \/ Failed
     \/ \E o \in Orders : Settle(o)
     \/ \E said \in {"rejected", "error"} : Refused(said)
  /\ UNCHANGED extra

(* Its memory begins anew with each process and each bar. *)
Anew ==
  /\ \/ Start \/ Stop \/ Crash \/ Claim
     \/ \E b \in 1..Bars : Skip(b)
  /\ Forget /\ UNCHANGED <<rests, marked, cancels>>

(* An order gets to the venue and rests there, or it does not. *)
SendRests(arrives) ==
  /\ Send /\ rests' = [rests EXCEPT ![This] = arrives]
  /\ UNCHANGED <<marked, cancels, own>>

(* The venue ends an order at any moment: a fill, or the end of the day. *)
Ends(o) ==
  /\ rests[o] /\ rests' = [rests EXCEPT ![o] = FALSE]
  /\ UNCHANGED <<vars, marked, cancels, own>>

(* live_orders._look, after Waiting.ready settled what had no answer. In doubt nothing is cancelled. *)
Look(doubt) ==
  /\ at = "idle" /\ ~Open /\ step \in {"none", "clear", "open"} /\ ~unsure
  /\ doubt => \E o \in Orders : rests[o]
  /\ step' = (IF \E o \in Orders : rests[o] THEN "open" ELSE "clear")
  /\ left' = (IF doubt THEN {} ELSE {o \in Orders : rests[o] /\ ~marked[o]})
  /\ UNCHANGED <<vars, rests, marked, cancels, one, unsure>>

(* live_orders._cancel: the mark, the cancel, what the order audit says of it, and the mark that is *)
(* taken back when the cancel did not leave. *)
MarkIt(o) ==
  /\ at = "idle" /\ step = "open" /\ o \in left /\ ~unsure
  /\ marked' = [marked EXCEPT ![o] = MarkFirst]
  /\ step' = "marked" /\ one' = o /\ left' = left \ {o}
  /\ UNCHANGED <<vars, rests, cancels, unsure>>

CancelLeaves(gone) ==
  /\ at = "idle" /\ step = "marked" /\ step' = "left"
  /\ cancels' = [cancels EXCEPT ![one] = IF @ < 2 THEN @ + 1 ELSE @]
  /\ rests' = (IF gone THEN [rests EXCEPT ![one] = FALSE] ELSE rests)
  /\ UNCHANGED <<vars, marked, left, one, unsure>>

CancelAnswered(clearly) ==
  /\ at = "idle" /\ step = "left" /\ step' = "open"
  /\ marked' = [marked EXCEPT ![one] = TRUE]
  /\ one' = Nobody /\ unsure' = ~clearly
  /\ UNCHANGED <<vars, rests, cancels, left>>

CancelStays ==
  /\ at = "idle" /\ step = "marked" /\ step' = "unsent"
  /\ UNCHANGED <<vars, rests, marked, cancels, left, one, unsure>>

UnmarkIt ==
  /\ at = "idle" /\ step = "unsent" /\ step' = "open" /\ one' = Nobody
  /\ marked' = [marked EXCEPT ![one] = FALSE]
  /\ UNCHANGED <<vars, rests, cancels, left, unsure>>

(* Waiting.ready: the account is read, then the bar can be claimed. A session that never sent anything *)
(* has nothing to look for. *)
ReadClear(b) ==
  /\ Read(b)
  /\ ClearFirst => step = "clear" \/ \A o \in Orders : ~reserved[o]
  /\ UNCHANGED extra

LNext ==
  \/ Same \/ Anew \/ CancelStays \/ UnmarkIt
  \/ \E yes \in BOOLEAN : SendRests(yes) \/ Look(yes) \/ CancelLeaves(yes) \/ CancelAnswered(yes)
  \/ \E o \in Orders : Ends(o) \/ MarkIt(o)
  \/ \E b \in 1..Bars : ReadClear(b)

LSpec == LInit /\ [][LNext]_lvars

(* ---- What a session promises: LIV-R22 of logic.json, from Spec 33 section 14.9 ---- *)

(* A new bar is claimed only when every earlier order is final, and no cancel lacks its answer. *)
LIV_R22_ALL_FINAL ==
  [][at' = "claimed" /\ at # "claimed" => (\A o \in Orders : ~rests[o]) /\ ~unsure]_lvars

(* An open order is cancelled once, over every wait, crash and comeback. *)
LIV_R22_ONE_CANCEL == \A o \in Orders : cancels[o] <= 1

(* Only an order that the session handed over is cancelled, with its mark on disk. *)
LIV_R22_ITS_OWN == [][\A o \in Orders : cancels'[o] > cancels[o] => reserved[o] /\ marked[o]]_lvars
=============================================================================
