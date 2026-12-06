---- MODULE Quiz ----
EXTENDS Naturals
VARIABLES running, job, display
vars == <<running,job,display>>
Init == /\ running = FALSE /\ job = "none" /\ display = "empty"
Change(r) == /\ running' = r /\ display' = "empty"
             /\ job' = IF job = "current" THEN "old" ELSE job
Dispatch == /\ running /\ job = "none" /\ job' = "current" /\ UNCHANGED <<running,display>>
Deliver == /\ job # "none" /\ job' = "none" /\ UNCHANGED running
           /\ display' = IF running /\ job = "current" THEN "answer" ELSE display
Next == Change(TRUE) \/ Change(FALSE) \/ Dispatch \/ Deliver
Spec == Init /\ [][Next]_vars
StoppedEmpty == ~running => display = "empty"
Fresh == [][display = "empty" /\ display' = "answer" => running /\ job = "current"]_vars
====
