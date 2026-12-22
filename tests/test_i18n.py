"""Every Russian phrase of the interface and the server needs an English one."""

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "frontend"
RUSSIAN = re.compile("[А-Яа-яЁё]")
ENTRY = re.compile(r"^  '(.*?)': '(.*)',$", re.MULTILINE)

CALL = re.compile(r"\btr(`|\(')")


def dictionary(name):
    source = (UI / "i18n.js").read_text("utf8")
    body = source.split(f"const {name} = {{\n")[1].split("\n};")[0]
    entries = ENTRY.findall(body)
    # Every line must be one entry, so no phrase escapes the checks below.
    assert len(entries) == len(body.splitlines()) == len(dict(entries))
    return dict(entries)


def template(source, at):
    """Split a template literal that starts after the backtick into text and code."""
    text, code, start = [""], [], at
    while source[at] != "`":
        if source[at] == "\\":
            text[-1] += source[at + 1]
            at += 2
        elif source.startswith("${", at):
            start = at = at + 2
            depth = 1
            while depth:
                if source[at] == "`":
                    at = template(source, at + 1)[2]
                    continue
                depth += {"{": 1, "}": -1}.get(source[at], 0)
                at += 1
            code.append(source[start : at - 1])
            text.append("")
        else:
            text[-1] += source[at]
            at += 1
    return text, code, at + 1


def phrases(source):
    """Return the keys passed to tr() and the source without them."""
    found, rest, at = [], "", 0
    while match := CALL.search(source, at):
        rest += source[at : match.start()]
        if match[1] == "`":
            text, code, at = template(source, match.end())
            key = "".join(
                part + (f"{{{i}}}" if i < len(code) else "")
                for i, part in enumerate(text)
            )
            for part in code:
                inner, outside = phrases(part)
                found += inner
                rest += outside
        else:
            at = source.index("')", match.end())
            key = source[match.end() : at]
            at += 2
        found.append(" ".join(key.split()))
    return found, rest + source[at:]


def server_messages(path):
    tree = ast.parse(path.read_text("utf8"))
    skip = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr):
            skip.add(body[0].value)  # Docstrings.
        if isinstance(node, ast.JoinedStr):
            skip.update(node.values)
            values = iter(range(len(node.values)))
            yield "".join(
                str(part.value)
                if isinstance(part, ast.Constant)
                else f"{{{next(values)}}}"
                for part in node.values
            )
    for node in ast.walk(tree):
        text = getattr(node, "value", None)
        if isinstance(node, ast.Constant) and node not in skip and type(text) is str:
            yield text


def test_interface_phrases_are_translated():
    known, used = dictionary("EN"), set()
    for path in sorted(UI.glob("*.js")):
        if path.name in ("i18n.js", "help.en.js"):
            continue
        source = path.read_text("utf8")
        if path.name == "help.js":
            source = source[source.index("const helpTopics = ") :]
        source = re.sub(r"^\s*//.*$", "", source, flags=re.MULTILINE)
        found, rest = phrases(source)
        used.update(found)
        # The API word and the name of the language itself stay Russian.
        rest = rest.replace("const RESET_WORD = 'УДАЛИТЬ'", "").replace("Русский", "")
        left = [line.strip() for line in rest.splitlines() if RUSSIAN.search(line)]
        assert not left, (path.name, left[:5])
    assert not {key for key in used if RUSSIAN.search(key)} - known.keys()
    assert not known.keys() - used


def test_server_messages_are_translated():
    known = dictionary("EN_SERVER")
    found = {
        text
        for folder in ("backend", "ml")
        for path in (ROOT / folder).glob("*.py")
        for text in server_messages(path)
        if RUSSIAN.search(text)
    }
    # The project title is data. The confirmation word is translated by the page.
    assert not found - known.keys() - {"Мой проект", "УДАЛИТЬ"}


def test_translations_keep_values_and_markup():
    for name in ("EN", "EN_SERVER"):
        for russian, english in dictionary(name).items():
            assert english and not RUSSIAN.search(english), russian
            assert '"' not in english and "<" not in english, russian
            assert sorted(re.findall(r"\{\d\}", russian)) == sorted(
                re.findall(r"\{\d\}", english)
            ), russian


def test_help_has_the_same_topics():
    def outline(source):
        topics = re.findall(r"id: '(\w+)'.*?body: `(.*?)`,", source, re.DOTALL)
        return [(name, re.findall(r"<[^>]+>", body)) for name, body in topics]

    russian = (UI / "help.js").read_text("utf8")
    english = (UI / "help.en.js").read_text("utf8")
    assert not RUSSIAN.search(english)
    assert len(outline(russian)) == 9
    for (name, tags), (other, translated) in zip(
        outline(russian), outline(english), strict=True
    ):
        assert (name, tags) == (other, translated)


def test_page_follows_the_project_language(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import app as module

    monkeypatch.setattr(module, "DB", tmp_path / "test.sqlite")
    # An untouched project follows Windows, a saved choice does not.
    monkeypatch.setattr(module, "LANGUAGE", "en")
    assert '<html lang="en">' in TestClient(module.app).get("/").text
    monkeypatch.setattr(module, "LANGUAGE", "ru")
    api = TestClient(module.app)
    page = api.get("/")
    assert '<html lang="ru">' in page.text
    tag = api.get("/api/state").headers["etag"]
    change = {"genres": [], "language": "en"}
    assert api.patch("/api/state", json=change, headers={"If-Match": tag}).is_success
    assert '<html lang="en">' in api.get("/").text


def test_language_of_windows(monkeypatch):
    import ctypes

    from backend.config import system_language

    if not hasattr(ctypes, "windll"):
        pytest.skip("Windows only")
    for code, expected in [(0x0419, "ru"), (0x0409, "en"), (0x0407, "en")]:
        monkeypatch.setattr(
            ctypes.windll.kernel32, "GetUserDefaultUILanguage", lambda code=code: code
        )
        assert system_language() == expected


def test_unknown_language_is_rejected(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import app as module

    monkeypatch.setattr(module, "DB", tmp_path / "test.sqlite")
    api = TestClient(module.app)
    change = {"genres": []}
    tag = api.get("/api/state").headers["etag"]
    change["language"] = "de"
    assert (
        api.patch("/api/state", json=change, headers={"If-Match": tag}).status_code
        == 422
    )
