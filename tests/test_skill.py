"""The skill on a fake bus: the fallback, teaching, "always", learning, sync, the panel and Blocks."""
import base64
import json

import pytest
from ovos_bus_client.message import Message

from conftest import sent


def say(text, **data):
    return Message("test", dict(data, utterance=text, lang="en-US"))


def test_fallback_answers_what_was_learned(skill):
    skill.learned.teach("what's the cat called", "The cat is called Whiskers.", "en-US")
    assert skill.handle_fallback(say("What's the cat called?")) is True
    assert skill.said == ["The cat is called Whiskers."]


def test_fallback_remembers_what_it_could_not_answer(skill):
    assert skill.handle_fallback(say("when does the bin lorry come")) is False
    assert skill.learned.open_questions("en")[0]["utterance"] == "when does the bin lorry come"
    skill.settings["collect"] = False
    skill.handle_fallback(say("what's the wifi password"))
    assert len(skill.learned.open_questions("en")) == 1


def test_teach_by_voice(skill):
    skill.handle_teach(say("the answer to what's the cat called is Whiskers",
                           question="what's the cat called", answer="Whiskers"))
    assert skill.said[-1] == "Got it. When someone asks what's the cat called, I'll say Whiskers."
    item = skill.learned.match("what's the cat called", "en")[0]
    assert item["answers"] == ["Whiskers"] and item["always"] is False
    share = sent(skill, "ovos.sync.set")[-1]
    assert share.data["ns"] == skill.skill_id and share.data["value"] == item


def test_always_becomes_an_intent_of_its_own(skill):
    skill.handle_teach(say("always: when I say hello you say hi there", question="always: hello", answer="hi there"))
    item = skill.learned.match("hello", "en")[0]
    assert item["always"] is True and skill.said[-1].startswith("Got it - and that's always mine")
    reg = sent(skill, "padatious:register_intent")[-1]
    name = f"{skill.skill_id}:learned.{item['id']}"
    assert reg.data["name"] == name and reg.data["samples"] == ["hello"]
    skill.bus.emit(Message(name, {"utterance": "hello"}))
    assert skill.said[-1] == "hi there"
    skill.handle_forget(say("forget the answer to hello", question="hello"))
    assert sent(skill, "detach_intent")[-1].data == {"intent_name": name}
    assert skill.said[-1] == "Forgotten: hello."


def test_teach_needs_both(skill):
    skill.handle_teach(say("the answer to is", question="", answer=""))
    assert skill.said[-1].startswith("I didn't catch both")


def test_lets_learn(skill):
    for q in ("what's the wifi password", "when does the bin lorry come", "who is the best", "what's for dinner"):
        skill.learned.note_unanswered(q, "en-US")
    skill.replies = ["It's on the router.", "skip", "forget it", "stop"]
    skill.handle_learn(say("let's learn"))
    assert "What should I answer?" in skill.said[0]
    # the newest first (all asked once): dinner answered, "who is the best" skipped,
    # the bin lorry forgotten, and then it stops before the wifi
    assert skill.learned.match("what's for dinner", "en")[0]["answers"] == ["It's on the router."]
    assert [q["utterance"] for q in skill.learned.open_questions("en")] == ["who is the best", "what's the wifi password"]
    assert skill.said[-1] == "That's it for now. I learned 1 new. 2 left for another time."


def test_nothing_to_learn(skill):
    skill.handle_learn(say("let's learn"))
    assert skill.said == ["There's nothing I couldn't answer just now. Ask me something hard!"]


def test_list(skill):
    skill.handle_list(say("what have you learned"))
    assert skill.said[-1].startswith("I haven't learned anything yet")
    skill.learned.teach("good night", "Sleep well.", "en")
    skill.learned.teach("what's the cat called", "Whiskers.", "en")
    skill.handle_list(say("what have you learned"))
    assert skill.said[-1] == "I've learned 2 answers - for example what's the cat called and good night."


def test_what_the_other_devices_learned(skill):
    other = {"id": "abc", "lang": "en", "questions": ["who made you"], "answers": ["Andreas did."], "t": 5e9}
    skill.bus.on("ovos.sync.get", lambda m: skill.bus.emit(m.response({"values": {"abc": other}})))
    skill.learned.teach("good night", "Sleep well.", "en")
    skill._ask_sync()
    assert skill.learned.match("who made you", "en")[0]["answers"] == ["Andreas did."]
    # what this device knew goes to the others
    assert any(m.data["key"] != "abc" for m in sent(skill, "ovos.sync.set"))


def test_sync_answers_for_other_skills_are_left_alone(skill):
    other = {"id": "abc", "lang": "en", "questions": ["who made you"], "answers": ["Andreas did."], "t": 5e9}
    skill.bus.emit(Message("ovos.sync.get.response", {"values": {"abc": other}}, {"fallback_learn_sync": "someone.else"}))
    assert skill.learned.answers() == []


def test_sync_changed_asks_again_without_waiting(skill):
    asked = []
    skill.bus.on("ovos.sync.get", lambda m: asked.append(m))
    skill.handle_sync_changed(Message("ovos.sync.changed", {"ns": ["someone.else"]}))
    skill.handle_sync_changed(Message("ovos.sync.changed", {"ns": [skill.skill_id]}))
    assert len(asked) == 1


def test_no_threads():
    import ovos_skill_fallback_learn as package
    from pathlib import Path
    code = Path(package.__file__).read_text()
    assert "Thread(" not in code and "wait_for_response" not in code


def test_can_answer(skill):
    msg = Message("ovos.skills.fallback.ping", {"utterances": ["what's the cat called"], "lang": "en-US"})
    skill.settings["collect"] = False
    assert skill.can_answer(msg) is False
    skill.learned.teach("what's the cat called", "Whiskers.", "en-US")
    assert skill.can_answer(msg) is True
    # remembering what nobody answered must not make it say yes to everything:
    # OVOS picks the first fallback that can answer, and "I don't understand" comes after
    skill.settings["collect"] = True
    assert skill.can_answer(Message("x", {"utterances": ["something else entirely"], "lang": "en-US"})) is False


def heard(skill, text):
    skill.handle_heard(Message("recognizer_loop:utterance", {"utterances": [text], "lang": "en-US"}))


@pytest.mark.parametrize("names", [("complete_intent_failure",), ("ovos.intent.unmatched",),
                                   ("ovos.intent.unmatched", "complete_intent_failure")])   # an alpha bus: both
def test_nobody_answered_is_remembered(skill, names):
    heard(skill, "when does the bin lorry come")
    for name in names:
        skill.bus.emit(Message(name))
    assert [q["utterance"] for q in skill.learned.open_questions("en")] == ["when does the bin lorry come"]


@pytest.mark.parametrize("name", ["speak", "ovos.utterance.speak"])
def test_i_dont_understand_is_remembered(skill, name):
    heard(skill, "what's the wifi password")
    skill.bus.emit(Message(name, {"utterance": "I don't understand."},
                           {"skill_id": "ovos-skill-fallback-unknown.openvoiceos"}))
    assert [q["utterance"] for q in skill.learned.open_questions("en")] == ["what's the wifi password"]


def test_an_answer_is_not_remembered(skill):
    heard(skill, "what time is it")
    skill.bus.emit(Message("speak", {"utterance": "It's ten."}, {"skill_id": "ovos-skill-date-time.openvoiceos"}))
    skill.bus.emit(Message("complete_intent_failure"))   # a later one, about nothing
    assert skill.learned.open_questions("en") == []


def test_remember_a_fact(skill):
    skill.handle_remember(say("remember that our dentist is Dr Hansen", subject="our dentist", answer="Dr Hansen"))
    assert skill.said[-1] == "I'll remember that. Your dentist is Dr Hansen."
    item = skill.learned.answers("en")[0]
    assert item["always"] is True and item["subject"] is True and item["questions"] == ["our dentist"]
    reg = sent(skill, "padatious:register_intent")[-1]
    assert "who is our dentist" in reg.data["samples"] and "our dentist" in reg.data["samples"]
    # found however it is asked, also in the fallback
    assert skill.handle_fallback(say("Who is our dentist?")) is True
    assert skill.said[-1] == "Your dentist is Dr Hansen."
    # remembered anew: the new answer in place of the old
    skill.handle_remember(say("remember that our dentist is Dr Berg", subject="our dentist", answer="Dr Berg"))
    assert skill.learned.answers("en")[0]["answers"] == ["Your dentist is Dr Berg."]


def test_remember_needs_both(skill):
    skill.handle_remember(say("remember that is", subject="", answer=""))
    assert skill.said[-1].startswith("I didn't catch both")


def test_learned_answers_never_grow_old(skill):
    item = skill.learned.teach("what's the insurance number", "It's 1234.", "en")
    item["t"] = 0.0          # taught long, long ago
    skill.learned.note_unanswered("something nobody knew", "en")
    assert skill.learned.match("what's the insurance number", "en")[0]["answers"] == ["It's 1234."]


def test_always_never_takes_stop(skill):
    skill.handle_teach(say("always: when I say stop you say no", question="always: stop", answer="no"))
    item = skill.learned.answers("en")[0]
    assert item["always"] is False and "has to stay with the skill" in skill.said[-1]
    assert not [m for m in sent(skill, "padatious:register_intent") if ":learned." in m.data["name"]]
    new = _ask(skill, "teach", {"question": "hey emkay", "answer": "yes?", "always": True})
    assert skill.learned.items[new["id"]]["always"] is False


def test_nothing_rude_is_learned(skill, monkeypatch):
    from ovos_skill_fallback_learn import manners
    monkeypatch.setattr(manners, "is_rude", lambda text, lang: "poop" in text.lower())
    skill.handle_teach(say("the answer to what's the cat called is poop", question="what's the cat called", answer="poop"))
    assert skill.said[-1] == "I'd rather not learn that one. Let's keep it friendly."
    assert skill.learned.answers() == []
    assert _ask(skill, "teach", {"question": "x y", "answer": "poop"})["error"].startswith("I'd rather not")
    good = _ask(skill, "teach", {"question": "what's the cat called", "answer": "Whiskers"})
    assert _ask(skill, "edit", {"id": good["id"], "answers": "Poop"}).get("error")
    assert skill.learned.items[good["id"]]["answers"] == ["Whiskers"]


def _heard_and_answered(skill, utterance, by="ovos-skill-wikipedia.openvoiceos"):
    skill.bus.emit(Message("recognizer_loop:utterance", {"utterances": [utterance], "lang": "en-US"}))
    skill.bus.emit(Message("speak", {"utterance": "Something not quite right."}, {"skill_id": by}))
    skill.bus.emit(Message("recognizer_loop:utterance", {"utterances": ["that's wrong"], "lang": "en-US"}))


def test_thats_wrong_learns_the_right_answer(skill):
    _heard_and_answered(skill, "who is our dentist")
    skill.replies = ["Dr Hansen on the corner"]
    skill.handle_wrong(say("that's wrong"))
    assert "What's the right answer to who is our dentist?" in skill.said[0]
    item = skill.learned.match("who is our dentist", "en")[0]
    assert item["answers"] == ["Dr Hansen on the corner"] and item["always"] is True
    assert skill.said[-1] == "Thanks - from now on, who is our dentist: Dr Hansen on the corner."


def test_thats_wrong_corrects_a_learned_answer(skill):
    skill.learned.teach("what's the cat called", "Whiskers.", "en-US")
    skill.handle_fallback(say("what's the cat called"))
    skill.replies = ["Mittens"]
    skill.handle_wrong(say("that's wrong"))
    assert skill.learned.match("what's the cat called", "en")[0]["answers"] == ["Mittens"]
    assert len(skill.learned.answers()) == 1


def test_thats_wrong_with_nothing_to_put_right(skill):
    skill.handle_wrong(say("that's wrong"))
    assert skill.said[-1].startswith("I'm not sure which answer you mean")
    skill.said.clear()
    _heard_and_answered(skill, "who is our dentist")
    skill._last["t"] -= 1000
    skill.handle_wrong(say("that's wrong"))
    assert skill.said[-1].startswith("I'm not sure which answer you mean")


def test_thats_wrong_ignores_its_own_lines(skill):
    skill.bus.emit(Message("recognizer_loop:utterance", {"utterances": ["let's learn"], "lang": "en-US"}))
    skill.bus.emit(Message("speak", {"utterance": "There's nothing"}, {"skill_id": skill.skill_id}))
    assert skill._last is None


def _ask(skill, name, data=None):
    answers = []
    skill.bus.on(f"ovos.fallback_learn.{name}.response", lambda m: answers.append(m.data))
    skill.bus.emit(Message(f"ovos.fallback_learn.{name}", data or {}))
    return answers[-1]


def test_the_control_panel(skill):
    assert _ask(skill, "form") == {"question": "", "answer": "", "always": False}
    new = _ask(skill, "teach", {"question": "what's the cat called", "answer": "Whiskers", "always": False})
    rows = _ask(skill, "answers")["items"]
    assert rows[0]["id"] == new["id"] and rows[0]["answers"] == "Whiskers"
    _ask(skill, "edit", {"id": new["id"], "answers": "Whiskers · Mr. Whiskers"})
    assert skill.learned.items[new["id"]]["answers"] == ["Whiskers", "Mr. Whiskers"]
    skill.learned.note_unanswered("when does the bin lorry come", "en-US")
    q = _ask(skill, "questions")["items"][0]
    _ask(skill, "answer", {"id": q["id"], "answer": "On Wednesdays."})
    assert skill.learned.match("when does the bin lorry come", "en")[0]["answers"] == ["On Wednesdays."]
    assert _ask(skill, "questions")["items"] == []
    skill.learned.note_unanswered("what's the wifi password", "en-US")
    _ask(skill, "skip", {"id": skill.learned.unanswered[0]["id"]})
    assert skill.learned.unanswered == []
    assert _ask(skill, "forget", {"id": new["id"]}) == {"forgotten": True}
    assert _ask(skill, "teach", {"question": "", "answer": "x"}).get("error")


def test_blocks_project(skill):
    skill.learned.teach("what's the cat called", "Whiskers.", "en-US")
    skill.learned.teach("good night", "Sleep well.", "en-US")
    skill.learned.edit(skill.learned.answers("en")[0]["id"], questions=["good night", "night night"])
    answer = _ask(skill, "export")
    assert answer["count"] == 2
    project = json.loads(base64.b64decode(answer["data"]))
    assert project["emkayBlocks"] == 1 and project["langs"] == ["en-US"] and project["title"] == "My answers"
    first = project["workspace"]["blocks"]["blocks"][0]
    assert first["type"] == "emkay_when_asked" and first["fields"]["TEXT"] == "Sleep well."
    chain = first["inputs"]["SENTENCES"]["block"]
    assert json.loads(chain["data"]) == {"en-US": "good night"}
    assert json.loads(chain["next"]["block"]["data"]) == {"en-US": "night night"}


def test_keep_it_as_a_file_and_bring_it_back(skill):
    skill.learned.teach("what's the cat called", "Whiskers.", "en-US")
    skill.learned.teach("hvad hedder katten", "Mis.", "da-DK")
    answer = _ask(skill, "export_json")
    assert answer["count"] == 2
    data = json.loads(base64.b64decode(answer["data"]))
    assert data["emkayLearned"] == 1 and len(data["items"]) == 2
    skill.learned.items.clear()
    raw = base64.b64decode(answer["data"])
    half = len(raw) // 2
    first = _ask(skill, "import", {"upload": "u1", "part": 0, "parts": 2, "data": base64.b64encode(raw[:half]).decode()})
    assert first == {"part": 0} and skill.learned.answers() == []
    done = _ask(skill, "import", {"upload": "u1", "part": 1, "parts": 2, "data": base64.b64encode(raw[half:]).decode()})
    assert done == {"imported": 2}
    assert skill.learned.match("hvad hedder katten", "da")[0]["answers"] == ["Mis."]
    assert sent(skill, "ovos.sync.set")
    bad = _ask(skill, "import", {"upload": "u2", "part": 0, "parts": 1, "data": base64.b64encode(b"nope").decode()})
    assert bad.get("error")


def test_a_page_to_print(skill):
    skill.learned.teach("what's the cat called", "Whiskers.", "en-US")
    skill.learned.teach("who is our dentist", "Dr Hansen, Strandvejen 12 (by the æble tree).", "en-US")
    answer = _ask(skill, "export_pdf")
    pdf = base64.b64decode(answer["data"])
    assert answer["count"] == 2 and pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF")
    assert b"What I have learned" in pdf and b"Dr Hansen, Strandvejen 12 \\(by the \xe6ble tree\\)." in pdf
