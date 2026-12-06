"""Replay each labelled transition in TLC's Ledger graph through the Rust EXE."""
import argparse
from collections import defaultdict, deque
import json
from pathlib import Path
import re
import subprocess
import tempfile

HERE=Path(__file__).resolve().parent


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jar",type=Path)
    parser.add_argument("binary",type=Path)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        dot=Path(tmp)/"ledger.dot"
        subprocess.run(["java","-XX:+UseParallelGC","-cp",str(args.jar.resolve()),"tlc2.TLC",
                        "-workers","1","-metadir",str(Path(tmp)/"states"),"-dump","dot,actionlabels",str(dot),"Ledger"],
                       cwd=HERE,stdout=subprocess.PIPE,check=True)
        lines=dot.read_text(encoding="utf8").splitlines()
    nodes={}
    edges=defaultdict(list)
    initial=None
    for line in lines:
        edge=re.match(r'^(-?\d+) -> (-?\d+) \[label="(\w+)"',line)
        if edge:
            src,dst,action=edge.groups()
            edges[src].append((dst,action))
            continue
        node=re.match(r'^(-?\d+) \[label="(.*)"',line)
        if node:
            id,label=node.groups()
            mode=re.search(r'mode = \\"(\w+)\\"',label)[1]
            previous=int(re.search(r"previous = (\d+)",label)[1])
            gain=int(re.search(r"credited = (\d+)",label)[1])
            nodes[id]=(mode,previous,gain)
            if 'style = filled' in line or 'style="filled"' in line or 'style=filled' in line:
                initial=id
    assert initial is not None and nodes[initial]==("baseline",0,0)
    routes={initial:[]}
    queue=deque([initial])
    while queue:
        src=queue.popleft()
        for dst,action in edges[src]:
            if dst not in routes:
                routes[dst]=routes[src]+[(src,dst,action)]
                queue.append(dst)
    assert len(routes)==len(nodes)
    events=[]
    expected=[]
    actions=set()
    for source,outgoing in edges.items():
        for target,action in outgoing:
            actions.add(action)
            events.append({"op":"reset"})
            expected.append(("baseline",0,0))
            total=0
            for i,(src,dst,label) in enumerate([*routes[source],(source,target,action)],1):
                mode,previous,gain=nodes[dst]
                event={"op":{"Sample":"sample","Pause":"pause","Resume":"start","Confirm":"confirm",
                             "Rebase":"rebase","Freeze":"freeze"}[label]}
                if label in {"Sample","Confirm","Rebase"}:
                    event.update(at=i,value=(0 if label=="Sample" and mode=="blocked" else previous),cap=4)
                total+=gain
                events.append(event)
                expected.append((mode,gain,total))
    assert actions=={"Sample","Pause","Resume","Confirm","Rebase","Freeze"}
    result=subprocess.run([str(args.binary.resolve()),"replay"],input="".join(json.dumps(e)+"\n" for e in events),
                          text=True,encoding="utf8",capture_output=True,check=True)
    got=[json.loads(line) for line in result.stdout.splitlines()]
    assert len(got)==len(expected)
    for i,(row,ref) in enumerate(zip(got,expected)):
        mode="baseline" if row["mode"]=="frozen" else row["mode"]
        assert (mode,row["gain"],row["total"])==ref,(i,events[i],row,ref)
    print(len(nodes),"states",sum(map(len,edges.values())),"labelled transitions",len(events),"Rust events")


if __name__=="__main__":
    main()
