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
"always", then the question is the skill's own and wins. "Husk at vores
tandlæge er Hansen" remembers a fact, found again however it is asked, and
"that's wrong" right after an answer puts it right. Nothing rude is learned
(good manners' word lists), and "always" never takes "stop" and the like.
With My Emkay what you teach one device, your others know too. Made for
Emkay, works on any OpenVoiceOS. Built on the idea of OVOSHatchery's
ovos-fallback-learn by JarbasAI. See README.md.

No threads of its own and nothing that waits for the bus: Emkay runs in a
browser (Pyodide), where neither works.
"""
import base64
import json
import random
import threading
import time

from ovos_bus_client.message import Message
from ovos_bus_names import add_event_both
from ovos_patient_listening import PatientListening
from ovos_utils import classproperty
from ovos_utils.process_utils import RuntimeRequirements
from ovos_workshop.decorators import fallback_handler, intent_handler
from ovos_workshop.skills.fallback import FallbackSkill

from . import manners
from .learned import Learned, fill, lang_of, normalize

BUS = "ovos.fallback_learn."
DEFAULTS = {
    "collect": True,          # remember what nobody could answer
    "per_session": 5,         # questions "let's learn" asks about in one go
}
#: the prefix of the intents learned answers become when they are "always"
ALWAYS = "learned."
#: "that's wrong" puts right an answer given at most this long ago (seconds)
WRONG_WINDOW = 120
#: an answer counts as the answer to what was said this soon after (seconds)
ANSWER_WINDOW = 30
#: the skill that says "I don't understand" (ovos-skill-fallback-unknown):
#: when it speaks, nobody could answer
UNKNOWN = "fallback-unknown"
#: marks this skill's own question to My Emkay's sync plugin, so its answer
#: is told from other skills' (the plugin answers with message.response)
SYNC_CONTEXT = "fallback_learn_sync"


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
        self._lock = threading.Lock()  # plain bookkeeping; no thread is started
        self._heard = None             # (what was said, lang, when)
        self._last = None              # the last answer to it: {question, lang, item_id, t}
        self._uploads = {}             # an import arriving in parts: id -> [parts]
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
                                  ("export", self.handle_export),
                                  ("export_json", self.handle_export_json),
                                  ("export_pdf", self.handle_export_pdf),
                                  ("import", self.handle_import)):
            self.add_event(BUS + msg_type, handler)
        self.add_event("ovos.sync.changed", self.handle_sync_changed)
        self.add_event("ovos.sync.get.response", self.handle_sync_values)
        # under the old names and the ovos.* ones (ovos-bus-names), once
        add_event_both(self, "recognizer_loop:utterance", self.handle_heard)
        add_event_both(self, "speak", self.handle_spoken)
        # nobody could answer: remembered, to ask about later
        add_event_both(self, "complete_intent_failure", self.handle_unanswered)
        self._register_always()
        self._ask_sync()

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

    def _ask_words(self):
        """The question words something remembered is asked with: "who is",
        "hvem er" ..."""
        return self._texts()["remember"]["ask"]

    def _is_protected(self, question):
        """Whether the question is one "always" must never take: stop, the
        wake word, going offline or online, "what happened?" ..."""
        said = " " + normalize(question) + " "
        return any(f" {normalize(w)} " in said for w in self._words("protected"))

    def _is_rude(self, *texts):
        return any(manners.is_rude(text, self.lang) for text in texts)

    def _has_word(self, utterance, key):
        said = " " + " ".join(w.strip(",.!?:;") for w in (utterance or "").lower().split()) + " "
        return any(f" {w} " in said for w in self._words(key))

    def _strip_words(self, text, key):
        words = (text or "").split()
        drop = set(self._words(key))
        return " ".join(w for w in words if w.lower().strip(",.!?:;") not in drop)

    # -- the answers, by voice --------------------------------------------------

    def can_answer(self, message):
        """Whether to be asked as a fallback: only when a learned answer fits.

        OVOS asks the fallbacks that can answer and picks the first of them,
        so saying yes to everything would keep "I don't understand"
        (ovos-skill-fallback-unknown) from ever being said. What nobody could
        answer is remembered from the bus instead (handle_unanswered)."""
        utterances = message.data.get("utterances") or [message.data.get("utterance", "")]
        lang = message.data.get("lang") or self.lang
        return any(self.learned.match(u, lang, self._ask_words())[0] for u in utterances)

    @fallback_handler(priority=95)
    def handle_fallback(self, message):
        """Last before "I don't understand": a learned answer, if there is
        one. If not, the question is remembered, to ask about later."""
        utterance = message.data.get("utterance", "")
        lang = message.data.get("lang") or self.lang
        item, slots = self.learned.match(utterance, lang, self._ask_words())
        if item:
            self.speak(fill(random.choice(item["answers"]), slots))
            self._answered(utterance, lang, item["id"])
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
        item = self._learn(question, answer, always)
        if item is None:
            return
        if always and not item.get("always"):
            self._say("not_always", question=question)
            return
        self._say("learned_always" if always else "learned", question=question, answer=answer)

    @intent_handler("remember.intent")
    def handle_remember(self, message):
        """"Husk at vores tandlæge er Hansen", "remember that the insurance
        number is 1234": kept as a fact, found again however it is asked
        ("hvem er vores tandlæge?"), and always this skill's - nothing else
        knows it, and something seldom asked must not be lost to a search."""
        subject = " ".join((message.data.get("subject") or "").split())
        answer = " ".join((message.data.get("answer") or "").split())
        if not subject or not answer:
            self._say("not_understood")
            return
        fact = self._fact(subject, answer)
        item = self._learn(subject, fact, always=True, subject=True, replace=True)
        if item is not None:
            self._say("remembered", fact=fact)

    def _fact(self, subject, answer):
        """"vores tandlæge" + "Hansen" -> "Jeres tandlæge er Hansen." - said
        back from the assistant's side ("our" -> "your")."""
        texts = self._texts()["remember"]
        swap = {k.lower(): v for k, v in texts.get("swap", {}).items()}
        words = [swap.get(w.lower(), w) for w in subject.split()]
        said = " ".join(words)
        said = said[:1].upper() + said[1:]
        return texts["answer"].format(subject=said, answer=answer.rstrip(".!"))

    def _learn(self, question, answer, always=False, lang=None, subject=False, replace=False, quiet=False):
        """Learn an answer - unless it is rude (then it says so, unless
        `quiet`, and returns None). "Always" is dropped for the questions
        it must never take."""
        if self._is_rude(question, answer):
            if not quiet:
                self._say("not_nice")
            return None
        if always and self._is_protected(question):
            always = False
        item = self.learned.teach(question, answer, lang or self.lang, always=always,
                                  subject=subject, replace=replace)
        self._share(item)
        self._register_always()
        return item

    # -- "that's wrong" ------------------------------------------------------------------

    def handle_heard(self, message):
        """What was just said (recognizer_loop:utterance), so the answer to it
        can be put right."""
        utterances = message.data.get("utterances") or []
        if utterances:
            self._heard = (utterances[0], message.data.get("lang") or self.lang, time.time())

    def handle_spoken(self, message):
        """Another skill answered what was just said: remember the pair, for
        "that's wrong". This skill's own lines are not answers to put right
        (its learned answers are noted where they are given)."""
        speaker = (message.context or {}).get("skill_id") or ""
        if speaker == self.skill_id or not self._heard:
            return
        if UNKNOWN in speaker:     # "I don't understand": nobody could answer
            return self.handle_unanswered(message)
        utterance, lang, heard_at = self._heard
        if time.time() - heard_at <= ANSWER_WINDOW and not self._is_wrong(utterance):
            self._answered(utterance, lang, None)
        self._heard = None             # answered: not one nobody could answer

    def handle_unanswered(self, message):
        """What was just said went unanswered (no skill took it, or only "I
        don't understand" did): remembered, when that is switched on, so it
        can be asked about later ("let's learn")."""
        if not self._heard:
            return
        utterance, lang, heard_at = self._heard
        self._heard = None             # noted once, however many say so
        if self._setting("collect") and not self._learning and \
                time.time() - heard_at <= ANSWER_WINDOW:
            self.learned.note_unanswered(utterance, lang)

    def _answered(self, utterance, lang, item_id):
        self._last = {"question": utterance, "lang": lang, "item_id": item_id, "t": time.time()}

    def _is_wrong(self, utterance):
        said = normalize(utterance)
        return any(normalize(w) == said for w in self._words("wrong"))

    @intent_handler("wrong.intent")
    def handle_wrong(self, message):
        """"That's wrong" just after an answer: "what's the right answer?" -
        and that is learned as the answer to the question, always (a learned
        answer that was wrong gets the new one in its place)."""
        last, self._last = self._last, None
        if not last or time.time() - last["t"] > WRONG_WINDOW:
            self._say("wrong_nothing")
            return
        reply = self.ask_patiently(self._line("wrong_ask", question=last["question"]))
        if not reply or self._has_word(reply, "stop") or self._has_word(reply, "skip") \
                or self._has_word(reply, "forget"):
            return
        item = self.learned.items.get(last["item_id"]) if last["item_id"] else None
        if item and not item.get("deleted"):
            if self._is_rude(reply):
                self._say("not_nice")
                return
            item = self.learned.edit(item["id"], answers=[reply])
            self._share(item)
            self._register_always()
        elif self._learn(last["question"], reply, always=True, lang=last["lang"], replace=True) is None:
            return
        self._say("wrong_learned", question=last["question"], answer=reply)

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
                if self._learn(entry["utterance"], reply) is not None:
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
        item = self.learned.find_item(question, self.lang) \
            or self.learned.match(question, self.lang, self._ask_words())[0]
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
                                      {"name": name, "samples": self._samples(item),
                                       "lang": self._full_lang(item["lang"]), "skill_id": self.skill_id},
                                      {"skill_id": self.skill_id}))
                self.add_event(name, self._always_handler(item_id))
                self._registered.add(item_id)

    def _samples(self, item):
        """The ways of asking an "always" answer: its questions - and for
        something remembered, also with the question words in front ("hvem
        er vores tandlæge")."""
        samples = list(item["questions"])
        if item.get("subject") and item.get("lang") == lang_of(self.lang):
            samples += [f"{w} {q}" for q in item["questions"] for w in self._ask_words()]
        return samples

    def _full_lang(self, lang):
        return self.lang if lang_of(self.lang) == lang else lang

    def _always_handler(self, item_id):
        def handler(message):
            item = self.learned.items.get(item_id)
            if item and not item.get("deleted"):
                slots = {k: v for k, v in message.data.items() if isinstance(v, str)}
                self.speak(fill(random.choice(item["answers"]), slots))
                self._answered(message.data.get("utterance", ""), item.get("lang") or self.lang, item_id)
        return handler

    # -- sharing with your other devices (My Emkay) ----------------------------------

    def _share(self, item):
        self.bus.emit(Message("ovos.sync.set", {"ns": self.skill_id, "key": item["id"], "value": item}))

    def _share_deleted(self, item_id):
        self._share(self.learned.items[item_id])

    def _ask_sync(self):
        """Ask My Emkay's sync plugin what your other devices have learned.
        Its answer comes as a message (handle_sync_values) - nothing waits
        for it, which a browser couldn't. Without the plugin nothing answers,
        and the skill simply remembers on this device."""
        self.bus.emit(Message("ovos.sync.get", {"ns": self.skill_id}, {SYNC_CONTEXT: self.skill_id}))

    def handle_sync_values(self, message):
        """What your other devices have learned, taken in - only the answer
        to this skill's own question."""
        if (message.context or {}).get(SYNC_CONTEXT) != self.skill_id:
            return
        values = message.data.get("values")
        if not isinstance(values, dict):
            return
        if self.learned.merge(values):
            self._register_always()
        # what this device knew before it joined goes along to the others
        for item_id, item in list(self.learned.items.items()):
            if item_id not in values:
                self._share(item)

    def handle_sync_changed(self, message):
        if self.skill_id in (message.data.get("ns") or []):
            self._ask_sync()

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
        item = self._learn(question, answer, bool(data.get("always")), quiet=True)
        self.bus.emit(message.response({"id": item["id"]} if item else {"error": self._line("not_nice")}))

    def handle_panel_answer(self, message):
        """An unanswered question, answered by typing in the panel."""
        data = message.data or {}
        entry = next((e for e in self.learned.unanswered if e["id"] == data.get("id")), None)
        answer = (data.get("answer") or data.get("value") or "").strip()
        if not entry or not answer:
            self.bus.emit(message.response({"error": "unknown question or no answer"}))
            return
        item = self._learn(entry["utterance"], answer, quiet=True)
        self.bus.emit(message.response({"id": item["id"]} if item else {"error": self._line("not_nice")}))

    def handle_panel_edit(self, message):
        """A learned answer changed in the panel: its answers ("a · b"),
        questions or "always"."""
        data = message.data or {}
        split = lambda text: [x.strip() for x in str(text).split("·")] if text is not None else None
        questions, answers = split(data.get("questions")), split(data.get("answers") or data.get("value"))
        if self._is_rude(*(questions or []), *(answers or [])):
            self.bus.emit(message.response({"error": self._line("not_nice")}))
            return
        always = data.get("always")
        current = self.learned.items.get(data.get("id")) or {}
        if always and self._is_protected((questions or current.get("questions") or [""])[0]):
            always = False
        item = self.learned.edit(data.get("id"), questions=questions, answers=answers, always=always)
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

    # -- keeping it: a file to save, a page to print, and bringing it back ------------

    def handle_export_json(self, message):
        """Everything learned, in every language, as JSON - to keep, move or
        import again."""
        raw = json.dumps(self.learned.export(), ensure_ascii=False, indent=1).encode("utf-8")
        self.bus.emit(message.response({"data": base64.b64encode(raw).decode("ascii"),
                                        "count": len(self.learned.answers())}))

    def handle_export_pdf(self, message):
        """What has been learned (in this language) as a page to print: the
        question, the answers, the other ways of asking it."""
        from .printout import pdf_base64
        texts = self._texts()["print"]
        items = sorted(self.learned.answers(self.lang), key=lambda i: normalize(i["questions"][0]))
        entries = [(i["questions"][0], i["answers"], i["questions"][1:]) for i in items]
        intro = texts["intro"].format(count=len(items), date=time.strftime("%Y-%m-%d"))
        self.bus.emit(message.response({"data": pdf_base64(texts["title"], intro, entries, texts["also_asked"]),
                                        "count": len(items)}))

    def handle_import(self, message):
        """A file exported before, uploaded in the control panel. It arrives
        in parts (base64); the last part brings it in. Nothing rude is taken."""
        data = message.data or {}
        upload, part, parts = data.get("upload"), int(data.get("part", 0)), int(data.get("parts", 1))
        chunks = self._uploads.setdefault(upload, [])
        chunks.append(base64.b64decode(data.get("data") or ""))
        if part + 1 < parts:
            self.bus.emit(message.response({"part": part}))
            return
        raw = b"".join(self._uploads.pop(upload, chunks))
        try:
            taken = self.learned.import_file(
                json.loads(raw.decode("utf-8")),
                check=lambda item: not self._is_rude(*item["questions"], *item["answers"]))
        except (ValueError, UnicodeDecodeError):
            self.bus.emit(message.response({"error": "not a file of learned answers"}))
            return
        for item in taken:
            self._share(item)
        self._register_always()
        self.bus.emit(message.response({"imported": len(taken)}))
