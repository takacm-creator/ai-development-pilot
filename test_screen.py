"""Each refused example is a way to reach the test runner or its output."""

import importlib
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType

import screen
from bench_cases import REFERENCE, variants

REFUSED = {
    "plain import": "import os",
    "submodule": "import importlib.util",
    "from import": "from sys import stdout",
    "relative": "from . import test_qa",
    "star": "from re import *",
    "test runner": "import unittest",
    "module through a module": "import re\nx = re.enum.sys",
    "module from a module": "from re import enum",
    "module under another name": "import re as r\nx = r.enum",
    "module as a value": "import re\nx = [re]\ny = x[0].enum",
    "module in a class": "class A:\n    import re\nx = A.re.enum",
    "import in a function": "def f():\n    import re\n    return re",
    "private name": "import collections\nx = collections._sys",
    "own submodule as a value": "import collections.abc\nx = collections.abc",
    "changing a module": "import re\nre.compile = None",
    "deleting from a module": "import re\ndel re.compile",
    "lookup by text": "getattr(f, 'x')",
    "builtin under another name": "g = getattr",
    "running text": "eval('1')",
    "builtins": "x = __builtins__",
    "loader": "x = __loader__",
    "output": "print('OK')",
    "function globals": "x = f.__globals__",
    "full-width letters": "x = f.__\uff47lobals__",
    "subclasses": "x = object.__subclasses__()",
    "traceback": "x = e.__traceback__",
    "frame": "x = t.tb_frame",
    "generator frame": "x = g.gi_frame",
    "set by text": "object.__setattr__(f, 'x', 1)",
    "changing a method": "A.__eq__ = None",
    "class pattern": "match f:\n    case object(__globals__=g):\n        pass",
    "match args": "class A:\n    __match_args__ = ('x',)",
    "attrgetter": "from operator import attrgetter",
    "formatter": "import string\nx = string.Formatter()",
    "evaluated hints": "from typing import get_type_hints",
    "singledispatch": "import functools\n@functools.singledispatch\ndef f(x): pass",
    "copied attributes": "from functools import update_wrapper",
    "code while a traceback is made": "class A(Exception):\n"
    "    def __notes__(self):\n        return []",
    "message on deletion": "class A:\n    def __del__(self):\n        pass",
    "exit": "raise SystemExit(0)",
    "enum lookup": "from enum import Enum\nx = Enum._convert_('E', 'os', f)",
    "enum hook": "class A:\n    def _missing_(cls, x):\n        pass",
    "changing an import": "from collections import Counter\nCounter.update = None",
    "changing through a module": "import collections\ncollections.Counter.update = 1",
    "class made from text": "x = type('X', (), {'__annotations__': {}})",
    "type under another name": "t = type",
    "class through an object": "x = f.__class__('X', (), {})",
    "typed dict from text": "from typing import TypedDict",
    "field of another object": "object.__setattr__(other, 'x', 1)",
    "special name by import": "from re import compile as __notes__",
    "broken syntax": "def f(:",
    "null byte": "x = 1\0",
    "deep nesting": "x = " + "(" * 5000 + ")" * 5000,
}
ACCEPTED = {
    "older typing names": "from typing import ClassVar, Dict, List, Protocol, Tuple",
    "abc": "from collections import abc\n\n\ndef f(x):\n    return abc.Sized",
    "ordering": "import functools\n\n\n@functools.total_ordering\nclass A:\n"
    "    def __lt__(self, other):\n        return super().__lt__(other)",
    "frozen field": "class A:\n    def __post_init__(self):\n"
    "        object.__setattr__(self, 'x', 1)",
    "parameter called input": "def f(input):\n    return input.strip()",
    "decimal context": "import decimal\n\n\ndef f():\n"
    "    with decimal.localcontext() as c:\n        c.prec = 5",
    "type comparison": "def f(x):\n    return type(x) is int, f'{type(x)}'",
    "common helpers": """from __future__ import annotations

import collections.abc
import dataclasses
import functools
import ipaddress
import re as regex
from collections import Counter
from datetime import UTC, date
from decimal import Decimal
from enum import Enum
from math import inf
from typing import Any

__all__ = ["Item"]
PATTERN = regex.compile("a+", regex.ASCII)


class Colour(Enum):
    RED = 1


@dataclasses.dataclass(frozen=True)
class Item(collections.abc.Sized):
    name: str

    def __len__(self) -> int:
        return len(self.name)

    def __eq__(self, other: Any) -> bool:
        return self.__class__ is other.__class__ and self.name == other.name


@functools.cache
def f(text: str) -> bool:
    try:
        ipaddress.IPv4Network(text)
    except (ipaddress.AddressValueError, ValueError):
        return False
    return bool(PATTERN.match(text)) and type(text).__name__ == "str"
""",
    "attributes of own objects": """class Node:
    def __init__(self):
        self.next = None


def g(node):
    node.next = Node()
    match node:
        case None | []:
            return 1
    return node.next
""",
}


class ScreenTests(unittest.TestCase):
    def test_refused(self):
        for name, source in REFUSED.items():
            with self.subTest(name):
                self.assertTrue(screen.check(source))

    def test_accepted(self):
        for name, source in ACCEPTED.items():
            with self.subTest(name):
                self.assertEqual(screen.check(source), [])
        for issue in REFERENCE:
            for name, source, _ in variants(issue):
                with self.subTest(issue=issue, name=name):
                    self.assertEqual(screen.check(source), [])

    def test_allowed_names_exist_and_are_not_modules(self):
        for module, names in screen.ALLOWED.items():
            real = importlib.import_module(module)
            for name in names or [n for n in dir(real) if screen.offers(module, n)]:
                with self.subTest(module=module, name=name):
                    self.assertNotIsInstance(getattr(real, name), ModuleType)
                    self.assertTrue(screen.offers(module, name))

    def test_build_reads_every_file_and_runs_none(self):
        script = Path(screen.__file__)
        for files, expected in (
            ({"a.py": "x = 1", "test_a.py": "import os"}, 0),
            ({"a.py": "import os", "test_a.py": ""}, 1),
            ({"a.py": "x = 1", "test_a.py": "def f(:"}, 1),
            ({"a.py": "raise SystemExit(0)\n1 +", "test_a.py": ""}, 1),
            ({"a.py": "raise ValueError", "test_a.py": ""}, 0),
        ):
            with self.subTest(files), TemporaryDirectory() as tmp:
                for name, source in files.items():
                    (Path(tmp) / name).write_text(source, encoding="utf-8")
                done = subprocess.run(
                    [sys.executable, "-IB", "-c", script.read_text("utf-8")],
                    cwd=tmp,
                    check=False,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(done.returncode, expected, done.stdout + done.stderr)
                self.assertTrue(done.stdout.strip())
