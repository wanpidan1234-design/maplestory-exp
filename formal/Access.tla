---- MODULE Access ----
VARIABLES route, host, origin, bearer, privateData, queued
vars == <<route,host,origin,bearer,privateData,queued>>
Routes == {"static","preflight","state","mutate","unknown"}
Origins == {"absent","allowed","other"}
Request == /\ route' \in Routes /\ host' \in BOOLEAN /\ origin' \in Origins /\ bearer' \in BOOLEAN
           /\ LET permitted == host' /\ origin' # "other" /\ bearer'
              IN /\ privateData' = (route' = "state" /\ permitted)
                 /\ queued' = (route' = "mutate" /\ permitted)
Init == /\ route = "static" /\ host = FALSE /\ origin = "absent" /\ bearer = FALSE
        /\ privateData = FALSE /\ queued = FALSE
Spec == Init /\ [][Request]_vars
Authorized == privateData \/ queued => host /\ origin \in {"allowed","absent"} /\ bearer
PreflightPublic == route \in {"static","preflight","unknown"} => ~privateData /\ ~queued
====
