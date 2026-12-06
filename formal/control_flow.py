"""Build a finite TLA program-counter graph from Python bytecode and JS code paths."""
import argparse
import dis
import json
from pathlib import Path
import subprocess
import sys
import types

ROOT = Path(__file__).resolve().parent
TERMINALS = {"RETURN_VALUE", "RETURN_CONST", "RAISE_VARARGS", "RERAISE"}
UNCONDITIONAL = {"JUMP", "JUMP_FORWARD", "JUMP_BACKWARD", "JUMP_BACKWARD_NO_INTERRUPT", "JUMP_NO_INTERRUPT"}


def bytecode_graph(code):
    instructions = list(dis.get_instructions(code))
    starts = {instructions[0].offset}
    jumps = set(dis.hasjump)
    handlers = dis.Bytecode(code).exception_entries
    for entry in handlers:
        starts.update((entry.start,entry.end,entry.target))
    for i, op in enumerate(instructions):
        if op.opcode in jumps:
            starts.add(op.argval)
        if (op.opcode in jumps or op.opname in TERMINALS) and i+1 < len(instructions):
            starts.add(instructions[i+1].offset)
    blocks = {}
    for op in instructions:
        if op.offset in starts:
            block = blocks.setdefault(op.offset, [])
        block.append(op)
    labels = list(blocks)
    nodes = []
    for i,(label,ops) in enumerate(blocks.items()):
        op = ops[-1]
        edges = set()
        if op.opcode in jumps:
            edges.add(op.argval)
        if op.opname not in TERMINALS | UNCONDITIONAL and i+1 < len(labels):
            edges.add(labels[i+1])
        for handler in handlers:
            if any(handler.start <= inst.offset < handler.end for inst in ops):
                edges.add(handler.target)
        nodes.append(dict(id=label, line=ops[0].positions.lineno or code.co_firstlineno, next=sorted(edges)))
    yield dict(name=code.co_qualname,entry=labels[0],nodes=nodes)
    for child in code.co_consts:
        if isinstance(child,types.CodeType):
            yield from bytecode_graph(child)


def model(revision, directory, eslint):
    git = lambda *args: subprocess.check_output(["git",*args])
    sha = git("rev-parse","--verify",revision+"^{commit}").decode().strip()
    listing = git("ls-tree","-rz","--name-only",sha).decode().split("\0")
    entries, successors, owners, source = [], [], [], []
    for name in listing:
        if Path(name).name.startswith("test_") or name.startswith("tests/") or "/verification/" in name or name.startswith("map-atlas/data/"):
            continue
        if Path(name).suffix not in {".py",".js",".cjs"}:
            continue
        raw = git("show",sha+":"+name)
        if name.endswith(".py"):
            routines = bytecode_graph(compile(raw,name,"exec",dont_inherit=True))
        else:
            routines = json.loads(subprocess.check_output(["node",str(ROOT/"js_flow.cjs"),str(eslint.resolve())],input=raw))
        for routine in routines:
            ids = {node["id"]:i for i,node in enumerate(routine["nodes"],len(successors)+1)}
            entry = ids[routine["entry"]]
            entries.append(entry)
            for node in routine["nodes"]:
                successors.append({ids[target] for target in node["next"]})
                owners.append(entry)
                source.append([name,routine["name"],node["line"],node["id"]])
    def tlset(values):
        return "{"+",".join(map(str,sorted(values)))+"}"
    directory.mkdir(parents=True,exist_ok=True)
    # Never run arbitrary app commands while generating the graph.
    (directory/"BaselineFlow.tla").write_text(
        "---- MODULE BaselineFlow ----\nEXTENDS Naturals\nVARIABLE pc\nEntries == "+tlset(entries)+
        "\nEdges == <<\n"+",\n".join(map(tlset,successors))+"\n>>\nOwner == <<"+",".join(map(str,owners))+
        ">>\nInit == pc \\in Entries\nNext == pc' \\in Edges[pc] \\/ pc' = pc\nSpec == Init /\\ [][Next]_pc\n"+
        "WithinGraph == pc \\in 1.."+str(len(source))+
        "\nLocalEdges == [][Owner[pc'] = Owner[pc]]_pc\n====\n",encoding="utf-8")
    (directory/"BaselineFlow.cfg").write_text("SPECIFICATION Spec\nINVARIANT WithinGraph\nPROPERTY LocalEdges\n",encoding="utf-8")
    (directory/"source-map.json").write_text(json.dumps(dict(revision=sha,python=sys.version,blocks=source),ensure_ascii=False),encoding="utf-8")
    print(len({row[0] for row in source}),"modules,",len(entries),"routine entries,",len(source),"blocks,",sum(map(len,successors)),"edges")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision")
    parser.add_argument("directory",type=Path)
    parser.add_argument("eslint",type=Path,help="absolute path of the installed eslint package")
    args=parser.parse_args()
    model(args.revision,args.directory,args.eslint)
