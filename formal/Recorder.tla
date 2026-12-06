---- MODULE Recorder ----
EXTENDS Naturals
CONSTANT MaxSeq
VARIABLES phase, job, seq, durable, baseline, gain
vars == <<phase,job,seq,durable,baseline,gain>>
Init == /\ phase = "paused" /\ job = "none" /\ seq = 0 /\ durable = 0 /\ baseline = TRUE /\ gain = 0
Start == /\ phase = "paused" /\ phase' = "recording" /\ baseline' = TRUE /\ gain' = 0
         /\ UNCHANGED <<job,seq,durable>>
Invalidate(p) == /\ phase' = p /\ baseline' = TRUE /\ gain' = 0
                 /\ job' = (IF job = "current" THEN "old" ELSE job)
                 /\ UNCHANGED <<seq,durable>>
Capture == /\ phase = "recording" /\ job = "none" /\ job' = "current"
           /\ UNCHANGED <<phase,seq,durable,baseline,gain>>
Discard == /\ job = "old" /\ job' = "none" /\ UNCHANGED <<phase,seq,durable,baseline,gain>>
Persist == /\ phase = "recording" /\ job = "current" /\ job' = "none"
           /\ seq < MaxSeq /\ seq' = seq+1 /\ durable' = seq+1
           /\ gain' \in (IF baseline THEN {0} ELSE {0,1})
           /\ baseline' = FALSE /\ UNCHANGED phase
Fail == /\ phase = "recording" /\ job = "current" /\ phase' = "storage_error"
        /\ job' = "none" /\ UNCHANGED <<seq,durable,baseline,gain>>
Recover == /\ phase = "storage_error" /\ Invalidate("paused")
Next == Start \/ Capture \/ Discard \/ Persist \/ Fail \/ Recover
        \/ (phase = "recording" /\ Invalidate("paused")) \/ UNCHANGED vars
Spec == Init /\ [][Next]_vars
Committed == seq = durable /\ seq \in 0..MaxSeq
NoLateWrite == [][seq' # seq => phase = "recording" /\ job = "current"]_vars
RestartFree == [][baseline /\ seq' # seq => gain' = 0]_vars
====
