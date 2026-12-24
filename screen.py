# ruff: noqa: SIM905 - the lists of names are easier to read as text
"""Read candidate modules without running them. Used by the build stage.

Tests run in the same process as the candidate, so a candidate that reaches the
interpreter could print a passing report and exit. This check allows a short list of
imports and rejects the usual ways around it. It raises the bar for generated code;
it is not a proof against a determined attacker.
"""

import ast
import importlib
import re
import sys
from pathlib import Path
from types import ModuleType

ANY = None  # Every public name that the module itself defines.
ALLOWED = {
    "__future__": "annotations",
    "bisect": "bisect bisect_left bisect_right insort",
    "collections": "ChainMap Counter OrderedDict defaultdict deque namedtuple",
    "collections.abc": ANY,
    "dataclasses": "FrozenInstanceError asdict astuple dataclass field replace",
    "datetime": ANY,
    "decimal": ANY,
    "enum": "Enum Flag IntEnum IntFlag StrEnum auto unique",
    "fractions": ANY,
    "functools": "cache cached_property lru_cache partial reduce total_ordering",
    "heapq": ANY,
    "ipaddress": ANY,
    "itertools": ANY,
    "json": "JSONDecodeError dumps loads",
    "math": ANY,
    "operator": "add and_ eq floordiv ge gt itemgetter le lt mod mul ne neg or_ sub"
    " truediv xor",
    "re": ANY,
    "statistics": ANY,
    "string": "ascii_letters ascii_lowercase ascii_uppercase digits hexdigits"
    " octdigits printable punctuation whitespace",
    "textwrap": ANY,
    "typing": "Annotated Any Callable ClassVar Collection DefaultDict Deque Dict Final"
    " FrozenSet Generic Hashable Iterable Iterator List Literal Mapping MutableMapping"
    " NamedTuple NoReturn Optional Protocol Self Sequence Set Tuple TypeAlias TypeGuard"
    " TypeVar Union cast final overload runtime_checkable",
    "unicodedata": ANY,
}
ALLOWED = {module: names and set(names.split()) for module, names in ALLOWED.items()}
REFUSED = set(
    "SystemExit __import__ breakpoint compile delattr eval exec exit getattr globals"
    " help input locals open print quit setattr vars".split()
)
FRAMES = set(
    "ag_code ag_frame cr_code cr_frame f_back f_builtins f_code f_globals f_locals"
    " gi_code gi_frame tb_frame".split()
)
# Double-underscore names that ordinary classes define or call.
METHODS = {
    f"__{name}__"
    for name in (
        "abs add aenter aexit aiter and anext bool bytes call ceil complex contains"
        " delitem divmod enter eq exit float floor floordiv format ge getitem gt hash"
        " iadd iand ifloordiv imod imul index init int invert ior isub iter itruediv"
        " ixor le len lshift lt matmul missing mod mul ne neg new next or pos"
        " post_init pow radd rand repr reversed rfloordiv rlshift rmod rmul ror round"
        " rpow rrshift rshift rsub rtruediv rxor setitem str sub truediv trunc xor"
    ).split()
}
NAMES = {f"__{name}__" for name in "all class doc name qualname slots version".split()}


def special(name):
    return name.startswith("__") and name.endswith("__") and name not in METHODS | NAMES


def hidden(name):
    """True for enum internals such as _convert_, which can look up any module."""
    return bool(re.fullmatch("_[^_].*_", name)) and name not in ("_name_", "_value_")


def offers(module, name):
    """True when an allowed module may hand out this name."""
    if name.startswith("_") or module not in ALLOWED:
        return False
    if ALLOWED[module] is not ANY:
        return name in ALLOWED[module]
    real = importlib.import_module(module)
    value = getattr(real, name, real)
    if isinstance(value, ModuleType):
        return False
    if hasattr(real, "__all__"):
        return name in real.__all__
    return getattr(value, "__module__", module) in (module, f"_{module}", None)


class Screen(ast.NodeVisitor):
    def __init__(self, tree):
        self.found, self.modules, self.names = [], {}, set()
        self.top = {id(node) for node in tree.body}
        self.parameters, self.plain = set(), set()
        for node in ast.walk(tree):
            self.prepare(node)
        self.visit(tree)

    def prepare(self, node):
        """Collect what the visit needs to know about names used before or after."""
        if isinstance(node, ast.Import):
            for name in node.names:
                whole = name.name if name.asname else name.name.partition(".")[0]
                self.modules[name.asname or whole] = whole
        elif isinstance(node, ast.ImportFrom):
            for name in node.names:
                whole = f"{node.module}.{name.name}"
                if whole in ALLOWED and not node.level:
                    self.modules[name.asname or name.name] = whole
                else:
                    self.names.add(name.asname or name.name)
        elif isinstance(node, ast.arg):
            self.parameters.add(node.arg)
        elif isinstance(node, ast.Compare):
            self.plain |= {id(node.left), *map(id, node.comparators)}
        elif isinstance(node, ast.FormattedValue) or (
            isinstance(node, ast.Attribute)
            and node.attr in ("__name__", "__qualname__")
        ):
            self.plain.add(id(node.value))
        for field in ("name", "asname", "arg", "rest"):
            name = getattr(node, field, None)
            if isinstance(name, str) and (special(name) or hidden(name)):
                self.reject(node, f"the name {name} is not allowed")

    def reject(self, node, reason):
        self.found.append(f"line {getattr(node, 'lineno', '?')}: {reason}")

    def visit_Import(self, node):
        if id(node) not in self.top:
            self.reject(node, "import only at the top of the module")
        for name in node.names:
            if name.name not in ALLOWED:
                self.reject(node, f"import of {name.name} is not allowed")

    def visit_ImportFrom(self, node):
        if id(node) not in self.top:
            self.reject(node, "import only at the top of the module")
        for name in node.names:
            whole = "." * node.level + f"{node.module or ''}.{name.name}"
            if whole not in ALLOWED and (
                node.level or not offers(node.module, name.name)
            ):
                self.reject(node, f"import of {whole} is not allowed")

    def module(self, node):
        """Name the imported module that an expression stands for, if any."""
        if isinstance(node, ast.Name):
            return self.modules.get(node.id)
        if isinstance(node, ast.Attribute):
            parent = self.module(node.value)
            if parent and f"{parent}.{node.attr}" in ALLOWED:
                return f"{parent}.{node.attr}"
        return None

    def imported(self, node):
        """True for something taken from an imported module, such as Counter."""
        if isinstance(node, ast.Name):
            return node.id in self.names
        return isinstance(node, ast.Attribute) and bool(self.module(node.value))

    def visit_Attribute(self, node):
        name, changed = node.attr, not isinstance(node.ctx, ast.Load)
        if special(name) or hidden(name) or name in FRAMES:
            self.reject(node, f"attribute {name} is not allowed")
        if changed and name.endswith("__"):
            self.reject(node, f"changing {name} is not allowed")
        if name == "__class__" and id(node) not in self.plain:
            self.reject(node, "only compare __class__ or read its __name__")
        if self.imported(node.value):
            if changed:
                self.reject(node, f"changing {name} of an import is not allowed")
            if name.startswith("_") and name not in METHODS | NAMES:
                self.reject(node, f"private {name} of an import is not allowed")
        parent = self.module(node.value)
        if self.module(node):
            self.reject(node, "a module may only be used as module.name")
        elif parent:
            if changed:
                self.reject(node, f"changing {parent}.{name} is not allowed")
            if not offers(parent, name):
                self.reject(node, f"{parent}.{name} is not allowed")
        if not parent:
            self.visit(node.value)

    def visit_Name(self, node):
        shadowed = node.id == "input" and node.id in self.parameters
        if (node.id in REFUSED and not shadowed) or special(node.id) or hidden(node.id):
            self.reject(node, f"{node.id} is not allowed")
        if node.id == "type":
            self.reject(node, "only use type(x) to compare it or read its __name__")
        if node.id in self.modules:
            self.reject(node, "a module may only be used as module.name")

    def visit_Subscript(self, node):
        if not (isinstance(node.value, ast.Name) and node.value.id == "type"):
            self.visit(node.value)
        self.visit(node.slice)

    def visit_Call(self, node):
        values = [*node.args, *(keyword.value for keyword in node.keywords)]
        if self.reads_type(node):
            values = node.args
        elif self.sets_own_field(node):
            values = node.args[2:]
        else:
            self.visit(node.func)
        for value in values:
            self.visit(value)

    def reads_type(self, node):
        return (
            isinstance(node.func, ast.Name)
            and node.func.id == "type"
            and id(node) in self.plain
            and len(node.args) == 1
            and not isinstance(node.args[0], ast.Starred)
            and not node.keywords
        )

    def sets_own_field(self, node):
        """Accept object.__setattr__(self, "field", value) for frozen dataclasses."""
        return (
            ast.unparse(node.func) == "object.__setattr__"
            and len(node.args) == 3
            and not node.keywords
            and isinstance(node.args[0], ast.Name)
            and node.args[0].id == "self"
            and isinstance(node.args[1], ast.Constant)
            and isinstance(node.args[1].value, str)
            and not node.args[1].value.startswith("__")
        )

    def visit_MatchClass(self, node):
        self.reject(node, "class patterns are not allowed")


def check(source, name="module"):
    """Return the reasons to refuse a module. An empty list means it may run."""
    try:
        return Screen(ast.parse(source, name)).found
    except (SyntaxError, ValueError, RecursionError, MemoryError) as error:
        return [f"cannot be read: {type(error).__name__}: {error}"]


def rules():
    """Tell the developer role what this check accepts."""
    parts = []
    for module, names in ALLOWED.items():
        listed = f" ({', '.join(sorted(names))})" if names is not ANY else ""
        parts.append(module + listed)
    return (
        "The module is checked before it runs. Import only at the top, only from: "
        + "; ".join(parts)
        + ". Do not use "
        + ", ".join(sorted(REFUSED))
        + ", class patterns in match, or unusual double-underscore names. Use type(x)"
        " and x.__class__ only to compare them or read their __name__; to create an"
        " object, name its class. Use an imported module only as module.name and never"
        " change what you import. Return values; never print."
    )


def main():
    problems = []
    for path in sorted(Path().glob("*.py")):
        source = path.read_text(encoding="utf-8")
        try:
            compile(source, path.name, "exec", dont_inherit=True)
        except (SyntaxError, ValueError, RecursionError, MemoryError) as error:
            problems.append(f"{path.name}: {type(error).__name__}: {error}")
            continue
        if not path.name.startswith("test_"):
            problems += [f"{path.name}: {reason}" for reason in check(source)]
    print("\n".join(problems) or "Build check passed")
    return int(bool(problems))


if __name__ == "__main__":
    sys.exit(main())
