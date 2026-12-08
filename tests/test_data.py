"""Every language has every text, and the control panel's page agrees with them."""
import re

import pytest

from conftest import LANGS, ROOT, load

INTENTS = ("teach", "learn", "forget", "list", "remember", "wrong")


def _fields(text):
    return [set(re.findall(r"\{\w+\}", t)) for t in (text if isinstance(text, list) else [text])]


@pytest.mark.parametrize("lang", LANGS)
def test_every_language_has_every_text(lang):
    english = load(ROOT / "locale" / "en-US" / "learn.json")
    texts = load(ROOT / "locale" / lang / "learn.json")
    assert set(texts) == set(english)
    assert set(texts["say"]) == set(english["say"])
    for key, text in english["say"].items():
        for fields in _fields(texts["say"][key]):
            assert fields == _fields(text)[0], (lang, key)
    assert set(texts["words"]) == set(english["words"]) and all(texts["words"].values())
    assert texts["blocks"]["title"] and texts["blocks"]["description"]
    remember = texts["remember"]
    assert set(re.findall(r"\{\w+\}", remember["answer"])) == {"{subject}", "{answer}"}
    assert remember["ask"] and isinstance(remember["swap"], dict)
    assert set(texts["print"]) == {"title", "intro", "also_asked"}
    assert set(re.findall(r"\{\w+\}", texts["print"]["intro"])) == {"{count}", "{date}"}


@pytest.mark.parametrize("lang", LANGS)
def test_intents(lang):
    for name in INTENTS:
        lines = [l for l in (ROOT / "locale" / lang / f"{name}.intent").read_text(encoding="utf-8").splitlines() if l]
        assert len(lines) >= 3, (lang, name)
        for line in lines:
            assert line.count("(") == line.count(")") and "(|" not in line and "|)" not in line
        slots = {"teach": {"question", "answer"}, "forget": {"question"},
                 "remember": {"subject", "answer"}}.get(name, set())
        for line in lines:
            assert set(re.findall(r"\{(\w+)\}", line)) == slots, (lang, line)


@pytest.mark.parametrize("lang", LANGS)
def test_skill_json(lang):
    info = load(ROOT / "locale" / lang / "skill.json")
    assert info["skill_id"] == "ovos-skill-fallback-learn.emkay-voice" and info["author"] == "emkay-voice"
    assert info["license"] == "Apache-2.0" and "emkay" in info["tags"] and len(info["examples"]) >= 5


@pytest.mark.parametrize("lang", LANGS)
def test_control_panel_texts(lang):
    page = (ROOT / "controlpanel.json").read_text(encoding="utf-8")
    wanted = set(re.findall(r'"(learn\.[\w.]+)"', page))
    texts = load(ROOT / "locale" / lang / "controlpanel.json")
    assert wanted <= set(texts), sorted(wanted - set(texts))
