"""Index guarded writes and dispatch sites from the exact Git objects being audited.

Usage: python inventory.py REV output.json
Dependencies: tree-sitter and tree-sitter-javascript. No application imports.
"""
import argparse
import ast
import json
import re
import subprocess
from pathlib import Path

from tree_sitter import Language, Parser
import tree_sitter_javascript

JS = Parser(Language(tree_sitter_javascript.language()))
MUTATORS = {"clear", "reset", "set", "append", "add", "pop", "update",
            "discard", "put", "put_nowait", "set_result", "cancel", "replace"}


def python_sites(data):
    tree = ast.parse(data.decode("utf-8-sig"))
    found = []

    def walk(node, scope, guards):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = (*scope, node.name)
        if isinstance(node, ast.If):
            test = ast.unparse(node.test)
            for sub in node.body:
                walk(sub, scope, (*guards, test))
            for sub in node.orelse:
                walk(sub, scope, (*guards, f"not ({test})"))
            return
        if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign,
                             ast.Return, ast.Raise, ast.Delete)):
            found.append([node.lineno, ".".join(scope), guards, type(node).__name__, ast.unparse(node)])
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in MUTATORS or node.func.attr in {"execute", "executemany", "after", "bind"}:
                found.append([node.lineno, ".".join(scope), guards, "call", ast.unparse(node)])
        for child in ast.iter_child_nodes(node):
            walk(child, scope, guards)

    walk(tree, (), ())
    return found


def javascript_sites(data):
    root = JS.parse(data).root_node
    if root.has_error:
        raise ValueError("JavaScript parse error")
    found = []

    def walk(node, scope, guards):
        if node.type in {"function_declaration", "method_definition"}:
            scope = node.child_by_field_name("name").text.decode()
        if node.type == "if_statement":
            test = node.child_by_field_name("condition").text.decode()
            walk(node.child_by_field_name("consequence"), scope, (*guards, test))
            other = node.child_by_field_name("alternative")
            if other:
                walk(other, scope, (*guards, f"!{test}"))
            return
        if node.type in {"assignment_expression", "augmented_assignment_expression",
                         "update_expression", "return_statement", "throw_statement",
                         "call_expression", "variable_declarator"}:
            found.append([node.start_point.row+1, scope, guards, node.type, node.text.decode()])
        for child in node.named_children:
            walk(child, scope, guards)

    walk(root, "", ())
    return found


def git(*args):
    return subprocess.check_output(["git", *args])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    revision = git("rev-parse", "--verify", args.revision+"^{commit}").decode().strip()
    files = {}
    for name in git("ls-tree", "-rz", "--name-only", revision).decode().split("\0"):
        ext = Path(name).suffix
        if ext not in {".js", ".cjs", ".py", ".cmd", ".html"}:
            continue
        data = git("show", revision+":"+name)
        role = ("test" if Path(name).name.startswith("test_") or "/verification/" in name or name.startswith("tests/")
                else "data" if name.startswith("map-atlas/data/") else "product")
        if role == "data":
            sites = []
        elif ext == ".py":
            sites = python_sites(data)
        elif ext in {".js", ".cjs"}:
            sites = javascript_sites(data)
        else:
            sites = [[i, "", [], "entry", line] for i, line in enumerate(data.decode("utf-8-sig").splitlines(), 1)
                     if re.search(r"<script|\bon\w+\s*=|^\s*(?:if|call|goto|start|exit|python|set)\b", line, re.I)]
        files[name] = {"role": role, "sites": sites}
    args.output.write_text(json.dumps({"revision": revision, "files": files}, ensure_ascii=False), encoding="utf-8")
    for role in ("product", "test", "data"):
        group = [value for value in files.values() if value["role"] == role]
        print(role, len(group), "files", sum(len(value["sites"]) for value in group), "sites")


if __name__ == "__main__":
    main()
