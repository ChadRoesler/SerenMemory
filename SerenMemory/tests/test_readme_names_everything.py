"""
The README and the sample yaml name everything this service takes and answers
(9 Dec 2026).

A release went out with two new routes and a new knob and nothing about them
in either README. A look for more found, across three services, dozens of
config fields and routes no README named, and one knob removed a month earlier
still documented as working. Nothing had told anybody. So:

- every field of the config is named in each README and in the sample yaml
- every route in the source is named in each README

A new field or route fails this until it is written down.

A name is looked for as a whole word anywhere in the file. That checks a thing
is mentioned, not that what is said about it is true: the second half is still
a person's job.
"""
from __future__ import annotations

import dataclasses
import importlib
import re
from pathlib import Path

import pytest

PKG = "seren_memory"
SAMPLE = "seren-memory.yaml.sample"
# set by the service itself and never written by hand, so a sample has no line for it
NOT_IN_SAMPLE = set()
# served for the viewer or by the framework: not part of what a caller is told about
NOT_ROUTES = ("/docs", "/openapi", "/redoc", "/static", "/viewer/vendor")

HERE = Path(__file__).resolve().parent.parent          # the package's folder: its README and the sample
READMES = [p for p in (HERE / "README.md", HERE.parent / "README.md") if p.is_file()]

cfg = importlib.import_module(f"{PKG}.config")
SRC = Path(cfg.__file__).parent


def _is_cfg(c) -> bool:
    return isinstance(c, type) and (dataclasses.is_dataclass(c) or hasattr(c, "model_fields"))


def _fields() -> list[str]:
    """Every field name of every config class in the package's config module."""
    names: set[str] = set()
    classes = {c.__name__: c for c in vars(cfg).values() if _is_cfg(c) and c.__module__ == cfg.__name__}
    for c in classes.values():
        if dataclasses.is_dataclass(c):
            pairs = [(f.name, f.type) for f in dataclasses.fields(c)]
        else:
            pairs = [(n, f.annotation) for n, f in c.model_fields.items()]
        for name, kind in pairs:
            if getattr(kind, "__name__", str(kind)) not in classes:     # `server`, `storage`: a block's own name is not a setting
                names.add(name)
    return sorted(names)


def _routes() -> list[str]:
    """Every route in the source, as METHOD /path, read from the decorators."""
    out: set[str] = set()
    # a router mounted under a prefix where the app includes it (the first mount; a deprecated alias is not a second route)
    mounted: dict[str, str] = {}
    app_py = SRC / "app.py"
    if app_py.is_file():
        for m in re.finditer(r"include_router\(\s*(\w+?)_routes\.router\s*,\s*prefix\s*=\s*[\"']([^\"']+)[\"']",
                             app_py.read_text(encoding="utf-8", errors="replace")):
            alias = re.search(r"import\s+(\w+)\s+as\s+" + re.escape(m.group(1)) + r"_routes\b", app_py.read_text(encoding="utf-8", errors="replace"))
            mounted.setdefault((alias.group(1) if alias else m.group(1)) + ".py", m.group(2))
    for p in SRC.rglob("*.py"):
        text = p.read_text(encoding="utf-8", errors="replace")
        pre = re.search(r"APIRouter\([^)]*prefix\s*=\s*[\"']([^\"']*)[\"']", text)
        for m in re.finditer(r"@(?:router|app)\.(get|post|put|delete|patch)\(\s*[\"']([^\"']*)[\"']", text):
            path = mounted.get(p.name, "") + (pre.group(1) if pre else "") + m.group(2)
            if path and path != "/" and not path.startswith(NOT_ROUTES):
                out.add(f"{m.group(1).upper()} {path}")
    return sorted(out)


def _route_named(route: str, text: str) -> bool:
    """The route written out in full, a parameter under any name: `/short/{id}/preserve`."""
    path = re.escape(route.split(" ", 1)[1])
    return re.search(re.sub(r"\\{[^}]*\\}", r"\{[^}/]+\}", path) + r"(?![A-Za-z0-9_/{-])", text) is not None


def _named(name: str, text: str) -> bool:
    return re.search(r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])", text) is not None


def test_there_is_something_to_check():
    assert READMES, "no README beside the package"
    assert len(_fields()) > 10 and len(_routes()) > 5, "the config or the routes were not found: this test is checking nothing"


@pytest.mark.parametrize("readme", READMES, ids=lambda p: p.parent.name + "/" + p.name)
def test_a_readme_names_every_config_field(readme):
    text = readme.read_text(encoding="utf-8")
    missing = [n for n in _fields() if not _named(n, text)]
    assert not missing, f"{readme} never names these config fields: {missing}"


@pytest.mark.parametrize("readme", READMES, ids=lambda p: p.parent.name + "/" + p.name)
def test_a_readme_names_every_route(readme):
    text = readme.read_text(encoding="utf-8")
    missing = [r for r in _routes() if not _route_named(r, text)]
    assert not missing, f"{readme} never names these routes: {missing}"


def test_the_sample_yaml_names_every_config_field():
    sample = HERE / SAMPLE
    if not sample.is_file():
        pytest.skip("no sample yaml beside the package")
    text = sample.read_text(encoding="utf-8")
    missing = [n for n in _fields() if n not in NOT_IN_SAMPLE and not _named(n, text)]
    assert not missing, f"{SAMPLE} never names these config fields: {missing}"
