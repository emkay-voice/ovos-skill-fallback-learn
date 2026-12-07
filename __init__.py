# Copyright 2026 emkay-voice
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Teach the assistant answers.

"The answer to what's the cat called is Whiskers", "when I say good night,
you say sleep well". It remembers what nobody could answer, and "let's
learn" goes through those and asks you. Learned answers only fill the holes:
they are tried last, right before "I don't understand" - unless you say
"always", then the question is the skill's own and wins. With My Emkay what
you teach one device, your others know too. Made for Emkay, works on any
OpenVoiceOS. Built on the idea of OVOSHatchery's ovos-fallback-learn by
JarbasAI. See README.md.
"""
import random
import threading

from ovos_bus_client.message import Message
from ovos_patient_listening import PatientListening
from ovos_utils import classproperty
from ovos_utils.process_utils import RuntimeRequirements
from ovos_workshop.decorators import fallback_handler, intent_handler
from ovos_workshop.skills.fallback import FallbackSkill

from .learned import Learned, fill, lang_of

BUS = "ovos.fallback_learn."
DEFAULTS = {
    "collect": True,          # remember what nobody could answer
    "per_session": 5,         # questions "let's learn" asks about in one go
}
#: how long to wait for My Emkay's sync plugin (seconds)
SYNC_TIMEOUT = 2
#: the prefix of the intents learned answers become when they are "always"
ALWAYS = "learned."


class LearnSkill(PatientListening, FallbackSkill):

    @classproperty
    def runtime_requirements(self):
        return RuntimeRequirements(
            internet_before_load=False, network_before_load=False,
            requires_internet=False, requires_network=False,
            no_internet_fallback=True, no_network_fallback=True)

    def __init__(self, *args, **kwargs):
        self.learned = None
        self._registered = set()       # the "always" intents registered now
        self._learning = False         # a "let's learn" round is going on
        self._lock = threading.Lock()
        super().__init__(*args, **kwargs)

    def initialize(self):
        self.learned = Learned(self.file_system.path)
        for msg_type, handler in (("form", self.handle_panel_form),
                                  ("answers", self.handle_panel_answers),
                                  ("questions", self.handle_panel_questions),
                                  ("teach", self.handle_panel_teach),
                                  ("answer", self.handle_panel_answer),
                                  ("edit", self.handle_panel_edit),
                                  ("forget", self.handle_panel_forget),
                                  ("skip", self.handle_panel_skip),
                                  ("clear", self.handle_panel_clear),
                                  ("export", self.handle_export)):
            self.add_event(BUS + msg_type, handler)
        self.add_event("ovos.sync.changed", self.handle_sync_changed)
        self._register_always()
        threading.Thread(target=self._sync_in, daemon=True).start()

    # -- settings and texts ---------------------------------------------------

    def _setting(self, key):
        return self.settings.get(key, DEFAULTS[key])

    def _texts(self):
        return self.resources.load_json_file("learn.json")

    def _say(self, key, wait=False, **values):
        text = self._texts()["say"][key]
        if isinstance(text, list):
            text = random.choice(text)
        self.speak(text.format(**values), wait=wait)

    def _words(self, key):
        return [w.lower() for w in self._texts()["words"][key]]

    def _has_word(self, utterance, key):
        said = " " + " ".join(w.strip(",.!?:;") for w in (utterance or "").lower().split()) + " "
        return any(f" {w} " in said for w in self._words(key))

    def _strip_words(self, text, key):
        words = (text or "").split()
        drop = set(self._words(key))
        return " ".join(w for w in words if w.lower().strip(",.!?:;") not in drop)

    # -- the answers, by voice --------------------------------------------------

    @fallback_handler(priority=95)
    def handle_fallback(self, message):
        """Last before "I don't understand": a learned answer, if there is
        one. If not, the question is remembered, to ask about later."""
        utterance = message.data.get("utterance", "")
        lang = message.data.get("lang") or self.lang
        item, slots = self.learned.match(utterance, lang)
        if item:
            self.speak(fill(random.choice(item["answers"]), slots))
            return True
        if self._setting("collect") and not self._learning:
            self.learned.note_unanswered(utterance, lang)
        return False

    @intent_handler("teach.intent")
    def handle_teach(self, message):
        """"The answer to X is Y", "when I say X, you say Y" - add "always"
        to make it win over other skills."""
        question = message.data.get("question", "")
        answer = message.data.get("answer", "")
        utterance = message.data.get("utterance", "")
        always = self._has_word(utterance, "always")
        question = self._strip_words(question, "always")
        answer = self._strip_words(answer, "always")
        if not question or not answer:
            self._say("not_understood")
            return
        self._learn(question, answer, always)
        self._say("learned_always" if always else "learned", question=question, answer=answer)

    def _learn(self, question, answer, always=False, lang=None):
        item = self.learned.teach(question, answer, lang or self.lang, always=always)
        self._share(item)
        self._register_always()
        return item

    @intent_handler("learn.intent")
    def handle_learn(self, message):
        """"Let's learn": ask about what nobody could answer, a few at a time."""
        questions = self.learned.open_questions(self.lang)
        if not questions:
            self._say("nothing_to_learn")
            return
        self._learning = True
        taught = 0
        try:
            for entry in questions[:int(self._setting("per_session"))]:
                reply = self.ask_patiently(self._line("ask", question=entry["utterance"]))
                if not reply or self._has_word(reply, "stop"):
                    break
                if self._has_word(reply, "skip"):
                    continue
                if self._has_word(reply, "forget"):
                    self.learned.drop_unanswered(entry_id=entry["id"])
                    continue
                self._learn(entry["utterance"], reply)
                taught += 1
        finally:
            self._learning = False
        left = len(self.learned.open_questions(self.lang))
        self._say("learn_done", count=taught, left=left)

    def _line(self, key, **values):
        text = self._texts()["say"][key]
        if isinstance(text, list):
            text = random.choice(text)
        return text.format(**values)

    @intent_handler("forget.intent")
    def handle_forget(self, message):
        """"Forget the answer to X"."""
        question = message.data.get("question", "")
        item = self.learned.find_item(question, self.lang) or self.learned.match(question, self.lang)[0]
        if not item:
            self._say("not_known", question=question)
            return
        self.learned.forget(item["id"])
        self._share_deleted(item["id"])
        self._register_always()
        self._say("forgotten", question=item["questions"][0])

    @intent_handler("list.intent")
    def handle_list(self, message):
        """"What have you learned?" - how many, and a few of them."""
        items = self.learned.answers(self.lang)
        if not items:
            self._say("nothing_learned")
            return
        some = [i["questions"][0] for i in items[:3]]
        self._say("learned_list", count=len(items), some=self._join(some))

    def _join(self, words):
        word = self._texts()["say"]["and"]
        return words[0] if len(words) == 1 else ", ".join(words[:-1]) + f" {word} " + words[-1]

    # -- "always": a learned question as the skill's own intent ------------------------

    def _register_always(self):
        """Learned answers marked "always" become intents of this skill, so
        they win over other skills; the rest stay in the fallback."""
        with self._lock:
            wanted = {i["id"]: i for i in self.learned.answers() if i.get("always")}
            for item_id in list(self._registered):
                if item_id not in wanted:
                    name = f"{self.skill_id}:{ALWAYS}{item_id}"
                    self.bus.emit(Message("detach_intent", {"intent_name": name}))
                    self.remove_event(name)
                    self._registered.discard(item_id)
            for item_id, item in wanted.items():
                if item_id in self._registered:
                    continue
                name = f"{self.skill_id}:{ALWAYS}{item_id}"
                self.bus.emit(Message("padatious:register_intent",
                                      {"name": name, "samples": item["questions"],
                                       "lang": self._full_lang(item["lang"]), "skill_id": self.skill_id},
                                      {"skill_id": self.skill_id}))
                self.add_event(name, self._always_handler(item_id))
                self._registered.add(item_id)

    def _full_lang(self, lang):
        return self.lang if lang_of(self.lang) == lang else lang

    def _always_handler(self, item_id):
        def handler(message):
            item = self.learned.items.get(item_id)
            if item and not item.get("deleted"):
                slots = {k: v for k, v in message.data.items() if isinstance(v, str)}
                self.speak(fill(random.choice(item["answers"]), slots))
        return handler

    # -- sharing with your other devices (My Emkay) ----------------------------------

    def _share(self, item):
        self.bus.emit(Message("ovos.sync.set", {"ns": self.skill_id, "key": item["id"], "value": item}))

    def _share_deleted(self, item_id):
        self._share(self.learned.items[item_id])

    def _sync_in(self):
        """What your other devices have learned, taken in. Without the sync
        plugin nothing answers, and the skill simply remembers on this device."""
        answer = self.bus.wait_for_response(Message("ovos.sync.get", {"ns": self.skill_id}),
                                            "ovos.sync.get.response", timeout=SYNC_TIMEOUT)
        if not answer:
            return
        values = answer.data.get("values") or {}
        if self.learned.merge(values):
            self._register_always()
        # what this device knew before it joined goes along to the others
        for item_id, item in self.learned.items.items():
            if item_id not in values:
                self._share(item)

    def handle_sync_changed(self, message):
        if self.skill_id in (message.data.get("ns") or []):
            threading.Thread(target=self._sync_in, daemon=True).start()

    # -- the control panel -------------------------------------------------------------

    def _item_row(self, item):
        return {"id": item["id"], "question": item["questions"][0],
                "questions": " · ".join(item["questions"]), "answer": item["answers"][0],
                "answers": " · ".join(item["answers"]), "always": bool(item.get("always"))}

    def handle_panel_form(self, message):
        """The "teach an answer" form starts empty."""
        self.bus.emit(message.response({"question": "", "answer": "", "always": False}))

    def handle_panel_answers(self, message):
        self.bus.emit(message.response({"items": [self._item_row(i) for i in self.learned.answers(self.lang)]}))

    def handle_panel_questions(self, message):
        rows = [{"id": e["id"], "question": e["utterance"], "count": e.get("count", 1), "answer": ""}
                for e in self.learned.open_questions(self.lang)]
        self.bus.emit(message.response({"items": rows}))

    def handle_panel_teach(self, message):
        data = message.data or {}
        question, answer = (data.get("question") or "").strip(), (data.get("answer") or "").strip()
        if not question or not answer:
            self.bus.emit(message.response({"error": "a question and an answer"}))
            return
        item = self._learn(question, answer, bool(data.get("always")))
        self.bus.emit(message.response({"id": item["id"]}))

    def handle_panel_answer(self, message):
        """An unanswered question, answered by typing in the panel."""
        data = message.data or {}
        entry = next((e for e in self.learned.unanswered if e["id"] == data.get("id")), None)
        answer = (data.get("answer") or data.get("value") or "").strip()
        if not entry or not answer:
            self.bus.emit(message.response({"error": "unknown question or no answer"}))
            return
        item = self._learn(entry["utterance"], answer)
        self.bus.emit(message.response({"id": item["id"]}))

    def handle_panel_edit(self, message):
        """A learned answer changed in the panel: its answers ("a · b"),
        questions or "always"."""
        data = message.data or {}
        split = lambda text: [x.strip() for x in str(text).split("·")] if text is not None else None
        item = self.learned.edit(data.get("id"), questions=split(data.get("questions")),
                                 answers=split(data.get("answers") or data.get("value")),
                                 always=data.get("always"))
        if item:
            self._share(item)
            self._register_always()
        self.bus.emit(message.response({"id": item["id"]} if item else {"error": "unknown answer"}))

    def handle_panel_forget(self, message):
        item_id = (message.data or {}).get("id")
        done = self.learned.forget(item_id)
        if done:
            self._share_deleted(item_id)
            self._register_always()
        self.bus.emit(message.response({"forgotten": done}))

    def handle_panel_skip(self, message):
        self.bus.emit(message.response({"dropped": self.learned.drop_unanswered(entry_id=(message.data or {}).get("id"))}))

    def handle_panel_clear(self, message):
        self.learned.clear_unanswered()
        self.bus.emit(message.response({"cleared": True}))

    # -- Emkay Blocks ------------------------------------------------------------------

    def handle_export(self, message):
        """What has been learned, as a skill to open in Emkay Blocks: one
        "when someone says ... answer ..." per learned question. The answer
        is a project Blocks opens (blocks.emkay.ai/?open=...)."""
        from .blocks import project
        texts = self._texts()["blocks"]
        self.bus.emit(message.response(project(self.learned.answers(self.lang), self.lang, texts)))
