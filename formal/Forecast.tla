---- MODULE Forecast ----
EXTENDS Naturals, FiniteSets
VARIABLES source, left, consumed, plays, music
vars == <<source,left,consumed,plays,music>>
Tiers == {20,10,5}
Bands == {120,21,20,11,10,6,5,1,0}
Init == /\ source = "none" /\ left = 0 /\ consumed = {} /\ plays = 0 /\ music \in BOOLEAN
End == /\ source = "none" /\ source' \in {"clock","absence"}
       /\ left' = 120 /\ UNCHANGED <<consumed,plays,music>>
Confirm == /\ source = "clock" /\ source' = "absence" /\ UNCHANGED <<left,consumed,plays,music>>
Tick == /\ source # "none" /\ left' \in {v \in Bands : v <= left}
        /\ UNCHANGED <<source,consumed,plays,music>>
Due == {t \in Tiers : 0 < left /\ left <= t}
Poll == /\ source # "none" /\ consumed' = consumed \cup Due
        /\ plays' = IF music /\ Due \ consumed # {} THEN plays+1 ELSE plays
        /\ UNCHANGED <<source,left,music>>
Clear == /\ source' = "none" /\ left' = 0 /\ consumed' = {} /\ plays' = 0 /\ UNCHANGED music
Switch == /\ music' = ~music /\ UNCHANGED <<source,left,consumed,plays>>
Next == End \/ Confirm \/ Tick \/ Poll \/ Clear \/ Switch
Spec == Init /\ [][Next]_vars
Bounded == consumed \subseteq Tiers /\ plays <= Cardinality(consumed) /\ left \in Bands
Muted == [][~music => plays' <= plays]_vars
Fixed == [][source # "none" /\ source' # "none" => left' <= left]_vars
====
