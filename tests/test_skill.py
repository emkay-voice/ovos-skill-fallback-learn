"""The skill on a fake bus: the fallback, teaching, "always", learning, sync, the panel and Blocks."""
import base64
import json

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
    skill._sync_in()
    assert skill.learned.match("who made you", "en")[0]["answers"] == ["Andreas did."]
    # what this device knew goes to the others
    assert any(m.data["key"] != "abc" for m in sent(skill, "ovos.sync.set"))


def test_sync_changed_reloads(skill):
    asked = []
    skill.bus.on("ovos.sync.get", lambda m: asked.append(m))
    skill.handle_sync_changed(Message("ovos.sync.changed", {"ns": ["someone.else"]}))
    skill.handle_sync_changed(Message("ovos.sync.changed", {"ns": [skill.skill_id]}))
    import time
    time.sleep(0.2)
    assert len(asked) == 1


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
