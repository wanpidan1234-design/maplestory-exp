---- MODULE Kill ----
EXTENDS Naturals
VARIABLES alive, zero, held, counted, name, entries
vars == <<alive,zero,held,counted,name,entries>>
Init == /\ alive = 0 /\ zero = 0 /\ held = FALSE /\ counted = FALSE /\ name = "unknown" /\ entries = 0
Inc(v) == IF v < 2 THEN v+1 ELSE v
Positive == /\ alive' = Inc(alive) /\ zero' = 0 /\ held' = FALSE /\ UNCHANGED <<counted,name,entries>>
Empty == /\ zero' = Inc(zero) /\ held' \in (IF zero > 0 THEN BOOLEAN ELSE {FALSE})
         /\ UNCHANGED <<alive,counted,name,entries>>
Commit == /\ ~counted /\ alive >= 2 /\ zero >= 2 /\ held
          /\ counted' = TRUE /\ entries' = entries+1 /\ UNCHANGED <<alive,zero,held,name>>
Identify == /\ counted /\ name = "unknown" /\ name' = "confirmed"
            /\ UNCHANGED <<alive,zero,held,counted,entries>>
Break == /\ alive' = 0 /\ zero' = 0 /\ held' = FALSE /\ counted' = FALSE
         /\ name' = "unknown" /\ entries' = 0
Next == Positive \/ Empty \/ Commit \/ Identify \/ Break
Spec == Init /\ [][Next]_vars
ExactlyOnce == entries \in 0..1 /\ counted = (entries = 1)
HasEvidence == [][entries' > entries => alive = 2 /\ zero = 2 /\ held]_vars
RenameNoKill == [][name' = "confirmed" /\ name = "unknown" => entries' = entries]_vars
====
