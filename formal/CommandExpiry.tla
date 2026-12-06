---- MODULE CommandExpiry ----
EXTENDS Naturals
CONSTANT Atomic
VARIABLES future, pump
vars == <<future,pump>>
Init == /\ future = "pending" /\ pump = "inspect"
Cancel == /\ future = "pending" /\ future' = "cancelled" /\ UNCHANGED pump
Inspect ==
    /\ pump = "inspect"
    /\ IF future = "cancelled"
          THEN /\ pump' = "rescheduled" /\ UNCHANGED future
          ELSE IF Atomic
                  THEN /\ pump' = "rescheduled" /\ future' = "expired"
                  ELSE /\ pump' = "write" /\ UNCHANGED future
Expire ==
    /\ pump = "write"
    /\ IF future = "cancelled"
          THEN /\ pump' = "stopped" /\ UNCHANGED future
          ELSE /\ pump' = "rescheduled" /\ future' = "expired"
Next == Cancel \/ Inspect \/ Expire \/ UNCHANGED vars
Spec == Init /\ [][Next]_vars
PumpAlive == pump # "stopped"
====
