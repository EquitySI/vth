--------------------------- MODULE FollowUpsRules ---------------------------
(* What the follow-ups promise: issue 1163, QUEUE-R1 to R6. Statements only.   *)
EXTENDS FollowUps

GoesNow(i) == cur' = i /\ cur # i

(* QUEUE-R1: when the PC takes a text, no turn of the chat runs, unless another device started one after the read. *)
QUEUE_R1 == ~clash

(* QUEUE-R2: the first of the list goes, or the one the person picked. *)
QUEUE_R2 == [][\A i \in Texts : GoesNow(i) => (i = picked \/ (picked = 0 /\ i = queue[1]))]_vars

(* QUEUE-R3: a text that reached the PC, or may have, is never sent again. *)
QUEUE_R3 == \A i \in Texts : sent[i] <= 1

(* QUEUE-R4: after Stop or a failure no text goes until the person sends one, or resumes the list. *)
QUEUE_R4 == [][\A i \in Texts : GoesNow(i) => (~paused \/ i = picked)]_vars

(* QUEUE-R5: a text that was written waits, is on its way, is set apart, is at the PC, or was taken away by the person. *)
QUEUE_R5 == \A i \in 1..written : i \in Range(queue) \cup {cur} \cup unsure \cup took \cup gone

(* QUEUE-R6: a list that is not on hold gets on: every text in it goes sooner or later. *)
QUEUE_R6 == \A i \in Texts : [](i \in Range(queue) /\ ~held => <>(i \notin Range(queue) \/ held))
=============================================================================
