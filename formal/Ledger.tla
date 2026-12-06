---- MODULE Ledger ----
EXTENDS Naturals
CONSTANT Cap
VARIABLES mode, previous, credited
vars == <<mode, previous, credited>>
Values == 0..(Cap-1)
Init == /\ mode = "baseline" /\ previous = 0 /\ credited = 0
Sample(v) ==
    /\ mode \in {"baseline", "tracking"}
    /\ IF mode = "baseline"
          THEN /\ mode' = "tracking" /\ previous' = v /\ credited' = 0
          ELSE IF v >= previous
               THEN /\ UNCHANGED mode /\ previous' = v /\ credited' = v-previous
               ELSE /\ mode' = "blocked" /\ UNCHANGED previous /\ credited' = 0
AfterResolve == IF mode = "blockedPaused" THEN "paused" ELSE "tracking"
Confirm(v) == /\ mode \in {"blocked","blockedPaused"} /\ mode' = AfterResolve
              /\ credited' = Cap-previous+v /\ previous' = v
Rebase(v) == /\ mode \in {"blocked","blockedPaused"} /\ mode' = AfterResolve
             /\ previous' = v /\ credited' = 0
Pause == /\ mode' = IF mode \in {"blocked","blockedPaused"} THEN "blockedPaused" ELSE "paused"
         /\ credited' = 0 /\ UNCHANGED previous
Resume == /\ mode = "paused" /\ mode' = "baseline" /\ credited' = 0 /\ UNCHANGED previous
Freeze == /\ mode \in {"tracking","baseline"} /\ mode' = "baseline"
          /\ credited' = 0 /\ previous' = 0
Next == Pause \/ Resume \/ Freeze \/ \E v \in Values: Sample(v) \/ Confirm(v) \/ Rebase(v)
Spec == Init /\ [][Next]_vars
Typed == mode \in {"baseline","tracking","paused","blocked","blockedPaused"} /\ previous \in Values /\ credited \in 0..(2*Cap-1)
BaselineFree == [][mode = "baseline" /\ mode' = "tracking" => credited' = 0]_vars
OnlyConfirmed == [][credited' > 0 =>
                     (mode \in {"tracking","blocked"} /\ mode' = "tracking") \/
                     (mode = "blockedPaused" /\ mode' = "paused")]_vars
====
