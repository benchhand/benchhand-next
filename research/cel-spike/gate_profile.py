"""The checked profile: what the load gate enforces on top of the primary checker.

The primary (cel-cpp) proves names, fields, operand types and the result type. The profile adds three
things it cannot know, and the Rust runtime needs, by walking the expression's parse tree against the
scope's types:

  unsupported_projection  a path selects through a field the contract could not project exactly
                          (merged union, open object, mixed union). The primary would accept any member.
  presence_guard          an optional field is read without a has() guard that covers it. An absent
                          optional reads as the protobuf default on the primary and is an error on Rust.
  portable_subset         a construct on which the runtimes are known to differ, or are untested:
                          timezone overloads, size() of a string not guaranteed ASCII (Rust counts
                          bytes), has() on a list or map field (empty is absent on the primary only),
                          and any function outside the tested set.

The parse tree comes from cel-python's grammar (lark); only its parser is used.
"""

# pyright: reportMissingImports=false
from __future__ import annotations

from typing import Any

from errors import CompileError
from schema_types import DYN, Ty, TypeSet

MACROS = {"all", "exists", "exists_one", "map", "filter"}
NAMESPACES = {"math", "strings", "lists", "sets", "base64", "optional"}
TYPE_NAMES = {"int", "uint", "double", "bool", "string", "bytes", "list", "map", "null_type", "type"}
TYPE_NAMES |= {"timestamp", "duration", "dyn"}
# Functions and methods the suite exercises on both runtimes. Anything else is refused.
PORTABLE_CALLS = {
    "has", "size", "int", "uint", "double", "string", "bytes", "type", "dyn", "timestamp", "duration",
    "contains", "startsWith", "endsWith", "matches",
    "getFullYear", "getMonth", "getDayOfMonth", "getDayOfWeek", "getDayOfYear", "getHours",
    "getMinutes", "getSeconds", "getMilliseconds",
    "lowerAscii", "upperAscii", "replace", "split", "substring", "trim", "indexOf", "charAt", "join",
    "math.greatest", "math.least",
}  # fmt: skip
TIME_GETTERS = {c for c in PORTABLE_CALLS if c.startswith("get")}
STRING_TO_STRING = {"lowerAscii", "upperAscii", "replace", "substring", "trim", "charAt", "join"}
WRAPPERS = {"expr", "conditionalor", "conditionaland", "relation", "addition", "multiplication"}
WRAPPERS |= {"unary", "member", "primary", "paren_expr"}

Path = tuple[str, ...]


def _is_tree(node: Any) -> bool:
    return hasattr(node, "data") and hasattr(node, "children")


def _args(node: Any, skip: int) -> list[Any]:
    trees = [c for c in node.children[skip:] if _is_tree(c)]
    return list(trees[0].children) if trees and trees[0].data == "exprlist" else []


def _strip(node: Any) -> Any:
    """Descend through single-child wrappers; a three-child expr is a ternary and stays."""
    while _is_tree(node) and node.data in WRAPPERS and len(node.children) == 1:
        node = node.children[0]
    return node


def _path_of(node: Any) -> Path | None:
    node = _strip(node)
    if not _is_tree(node):
        return None
    if node.data == "ident":
        return (str(node.children[0]),)
    if node.data == "member_dot":
        base = _path_of(node.children[0])
        return None if base is None else (*base, str(node.children[1]))
    return None


def _macro_var(tree: Any) -> str:
    node = _strip(tree)
    return str(node.children[0])


class Guards:
    """What a condition proves about presence: paths present when it is true, and when it is false."""

    def __init__(self, pos: frozenset[Path] = frozenset(), neg: frozenset[Path] = frozenset()) -> None:
        self.pos, self.neg = pos, neg


class ProfileChecker:
    def __init__(self, types: TypeSet) -> None:
        self.types = types

    def check(self, tree: Any) -> None:
        self.walk(tree, dict(self.types.variables), frozenset())

    # --- presence analysis -------------------------------------------------------------------

    def guards(self, node: Any) -> Guards:
        node = _strip(node)
        if not _is_tree(node):
            return Guards()
        if node.data == "ident_arg" and str(node.children[0]) == "has":
            args = _args(node, 1)
            path = _path_of(args[0]) if len(args) == 1 else None
            return Guards(pos=frozenset({path})) if path else Guards()
        if node.data == "unary" and len(node.children) == 2 and node.children[0].data == "unary_not":
            inner = self.guards(node.children[1])
            return Guards(inner.neg, inner.pos)
        if node.data in ("conditionaland", "conditionalor") and len(node.children) == 2:
            left, right = self.guards(node.children[0]), self.guards(node.children[1])
            if node.data == "conditionaland":
                return Guards(pos=left.pos | right.pos)
            return Guards(pos=left.pos & right.pos, neg=left.neg | right.neg)
        return Guards()

    # --- the walk ----------------------------------------------------------------------------

    def walk(self, node: Any, scope: dict[str, Ty], held: frozenset[Path]) -> Ty:
        if not _is_tree(node):
            return DYN
        handler = getattr(self, "on_" + node.data, None)
        if handler is not None:
            return handler(node, scope, held)
        result = DYN
        for child in node.children:
            result = self.walk(child, scope, held)
        return result if len(node.children) == 1 else DYN

    def on_literal(self, node: Any, scope: dict[str, Ty], held: frozenset[Path]) -> Ty:
        tok = node.children[0]
        kind = {"INT_LIT": "int", "UINT_LIT": "int", "FLOAT_LIT": "double", "BOOL_LIT": "bool"}
        if getattr(tok, "type", "") in kind:
            return Ty(kind[tok.type])
        if getattr(tok, "type", "") == "BYTES_LIT":
            return Ty("bytes")
        if getattr(tok, "type", "") in ("STRING_LIT", "MLSTRING_LIT"):
            return Ty("string", ascii=str(tok).isascii())
        return DYN

    def on_ident(self, node: Any, scope: dict[str, Ty], held: frozenset[Path]) -> Ty:
        name = str(node.children[0])
        if name in TYPE_NAMES or name in NAMESPACES:
            return DYN
        if name not in scope:
            raise CompileError("undeclared", f"undeclared reference to '{name}'")
        return scope[name]

    def select(self, node: Any, scope: dict[str, Ty], held: frozenset[Path], in_has: bool) -> Ty:
        base, name = self.walk(node.children[0], scope, held), str(node.children[1])
        if base.kind == "dyn":
            raise CompileError("unsupported_projection", f"'.{name}' selects into a value of unknown shape")
        if base.kind == "map":
            return base.elem or DYN
        if base.kind != "msg":
            return DYN
        msg = self.types.messages[base.name]
        if name not in msg.fields:
            raise CompileError("field", f"undefined field '{name}' not found in struct '{base.name}'")
        fty = msg.fields[name]
        if fty.lossy:
            raise CompileError("unsupported_projection", f"'{base.name}.{name}' is a {fty.lossy}")
        if in_has:
            if fty.kind in ("list", "map"):
                raise CompileError("portable_subset", f"has() on collection field '{name}': use size()")
        elif name not in msg.required and fty.kind not in ("list", "map") and _path_of(node) not in held:
            raise CompileError("presence_guard", f"optional field '{name}' read without has()")
        return fty

    def on_member_dot(self, node: Any, scope: dict[str, Ty], held: frozenset[Path]) -> Ty:
        return self.select(node, scope, held, in_has=False)

    def on_member_index(self, node: Any, scope: dict[str, Ty], held: frozenset[Path]) -> Ty:
        base = self.walk(node.children[0], scope, held)
        self.walk(node.children[1], scope, held)
        if base.kind == "dyn":
            raise CompileError("unsupported_projection", "index into a value of unknown shape")
        return base.elem or DYN if base.kind in ("list", "map") else DYN

    def on_ident_arg(self, node: Any, scope: dict[str, Ty], held: frozenset[Path]) -> Ty:
        name, args = str(node.children[0]), _args(node, 1)
        if name == "has" and len(args) == 1:
            target = _strip(args[0])
            if _is_tree(target) and target.data == "member_dot":
                self.select(target, scope, held, in_has=True)
                return Ty("bool")
        self.call_allowed(name)
        arg_tys = [self.walk(a, scope, held) for a in args]
        if name == "size":
            self.size_portable(arg_tys[0] if arg_tys else DYN)
            return Ty("int")
        return {"int": Ty("int"), "double": Ty("double"), "string": Ty("string")}.get(name, DYN)

    def on_member_dot_arg(self, node: Any, scope: dict[str, Ty], held: frozenset[Path]) -> Ty:
        base_node, method, args = node.children[0], str(node.children[1]), _args(node, 2)
        ns = _path_of(base_node)
        if ns and ns[0] in NAMESPACES:
            self.call_allowed(f"{ns[0]}.{method}")
            for a in args:
                self.walk(a, scope, held)
            return DYN
        base = self.walk(base_node, scope, held)
        if method in MACROS and args:
            return self.macro(base, method, args, scope, held)
        self.call_allowed(method)
        for a in args:
            self.walk(a, scope, held)
        if method in TIME_GETTERS and args:
            raise CompileError("portable_subset", f"{method}() with a timezone argument is not portable")
        if method == "size":
            self.size_portable(base)
            return Ty("int")
        if method in STRING_TO_STRING:
            return Ty("string")
        return Ty("list", elem=Ty("string")) if method == "split" else DYN

    def macro(self, base: Ty, method: str, args: list[Any], scope: dict, held: frozenset[Path]) -> Ty:
        elem = base.elem if base.kind == "list" else Ty("string") if base.kind == "map" else DYN
        var = _macro_var(args[0])
        inner = {**scope, var: elem or DYN}
        cond_held = held
        tys = []
        for i, a in enumerate(args[1:]):
            tys.append(self.walk(a, inner, cond_held))
            if len(args) == 3 and i == 0:  # map(x, cond, f): f only runs where cond holds
                cond_held = held | self.guards(a).pos
        if method == "filter":
            return base
        if method == "map":
            return Ty("list", elem=tys[-1] if tys else DYN)
        return Ty("bool") if method != "exists_one" else Ty("bool")

    def on_expr(self, node: Any, scope: dict[str, Ty], held: frozenset[Path]) -> Ty:
        if len(node.children) != 3:
            return self.walk(node.children[0], scope, held)
        cond = self.guards(node.children[0])
        self.walk(node.children[0], scope, held)
        taken = self.walk(node.children[1], scope, held | cond.pos)
        self.walk(node.children[2], scope, held | cond.neg)
        return taken

    def on_conditionaland(self, node: Any, scope: dict[str, Ty], held: frozenset[Path]) -> Ty:
        if len(node.children) == 2:
            self.walk(node.children[0], scope, held)
            self.walk(node.children[1], scope, held | self.guards(node.children[0]).pos)
            return Ty("bool")
        return self.walk(node.children[0], scope, held)

    def on_conditionalor(self, node: Any, scope: dict[str, Ty], held: frozenset[Path]) -> Ty:
        if len(node.children) == 2:
            self.walk(node.children[0], scope, held)
            self.walk(node.children[1], scope, held | self.guards(node.children[0]).neg)
            return Ty("bool")
        return self.walk(node.children[0], scope, held)

    def on_relation(self, node: Any, scope: dict[str, Ty], held: frozenset[Path]) -> Ty:
        tys = [self.walk(child, scope, held) for child in node.children]
        return Ty("bool") if len(node.children) > 1 else tys[0]

    # --- portable subset ------------------------------------------------------------------------

    def call_allowed(self, name: str) -> None:
        if name not in PORTABLE_CALLS:
            raise CompileError("portable_subset", f"'{name}' is outside the tested function set")

    def size_portable(self, arg: Ty) -> None:
        if arg.kind == "string" and not arg.ascii:
            raise CompileError(
                "portable_subset", "size() of a string not guaranteed ASCII (Rust counts bytes)"
            )
        if arg.kind == "dyn":
            raise CompileError("portable_subset", "size() of a value whose type is not known")
