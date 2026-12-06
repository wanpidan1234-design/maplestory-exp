---- MODULE ReviewQueue ----
EXTENDS Naturals, FiniteSets
CONSTANT Events, MaxAttempts
VARIABLES phase, attempt, owner
vars == <<phase,attempt,owner>>
Workers == {"A","B"}
Init == /\ phase = [e \in Events |-> "pending"] /\ attempt = [e \in Events |-> 0]
        /\ owner = [e \in Events |-> "none"]
Claim(e,w) ==
    /\ \A other \in Events: phase[other] # "claimed"
    /\ phase[e] = "pending" /\ owner' = [owner EXCEPT ![e] = w]
    /\ phase' = [phase EXCEPT ![e] = "claimed"] /\ attempt' = [attempt EXCEPT ![e] = @+1]
Finish(e,w,token) ==
    /\ phase[e] = "claimed" /\ owner[e] = w /\ token = attempt[e]
    /\ phase' = [phase EXCEPT ![e] = "completed"] /\ UNCHANGED <<owner,attempt>>
ReleaseOrExpire(e) ==
    /\ phase[e] = "claimed" /\ phase' = [phase EXCEPT ![e] = IF attempt[e] = MaxAttempts THEN "exhausted" ELSE "pending"]
    /\ owner' = [owner EXCEPT ![e] = "none"] /\ UNCHANGED attempt
Next == (\E e \in Events, w \in Workers: Claim(e,w) \/ (\E t \in 1..MaxAttempts: Finish(e,w,t)))
        \/ (\E e \in Events: ReleaseOrExpire(e)) \/ UNCHANGED vars
Spec == Init /\ [][Next]_vars
Exclusive == Cardinality({e \in Events : phase[e] = "claimed"}) <= 1
Attempts == \A e \in Events: attempt[e] <= MaxAttempts /\ (phase[e] = "exhausted" => attempt[e] = MaxAttempts)
Terminal == [][\A e \in Events: phase[e] \in {"completed","exhausted"} => phase'[e] = phase[e]]_vars
====
