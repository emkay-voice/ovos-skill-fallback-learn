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

"""What the assistant has learned, and finding the answer to what is said.

An answer is kept as data - never as files in the skill's folder, which may
not be writable - so it can be shared with your other devices and opened in
Emkay Blocks:

    {"id": "a1b2c3", "lang": "da", "questions": ["hvad hedder katten"],
     "answers": ["Katten hedder Mis."], "always": false, "t": 1765000000.0}

A question may hold slots, "hvornår har {navn} fødselsdag", and its answer
use them, "Det ved jeg ikke, men {navn} er sød."  A deleted answer stays as
{"id", "deleted": true, "t"}, so the deletion reaches the other devices too.
"""
import difflib
import json
import re
import secrets
import time
import unicodedata
from pathlib import Path

#: how close what is said must be to a learned question (0..1)
MATCH = 0.86
#: how many unanswered questions are kept, newest first
KEEP_UNANSWERED = 100
_SLOT = re.compile(r"\{(\w+)\}")


def lang_of(lang):
    """The language without its country: "da-DK" -> "da"."""
    return (lang or "en").lower().replace("_", "-").split("-")[0]


def normalize(text):
    """Lower case, no punctuation, single spaces - what is compared."""
    text = unicodedata.normalize("NFC", (text or "").lower())
    text = re.sub(r"[^\w\s{}']", " ", text)
    return " ".join(text.split())


def _pattern(question):
    """A question with slots as a regular expression, or None without any."""
    q = normalize(question)
    if not _SLOT.search(q):
        return None
    parts = _SLOT.split(q)
    regex = ""
    for i, part in enumerate(parts):
        regex += re.escape(part) if i % 2 == 0 else f"(?P<{part}>.+?)"
    return re.compile("^" + regex + "$")


def fill(answer, slots):
    """An answer with the slots' values put in: "{navn}" -> "Emil"."""
    return _SLOT.sub(lambda m: slots.get(m.group(1), m.group(0)), answer)


class Learned:
    """The learned answers and the questions nobody answered, in two JSON
    files in the skill's data folder."""

    def __init__(self, folder, clock=time.time):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        self.items = self._read("learned.json", {})
        self.unanswered = self._read("unanswered.json", [])

    # -- files ---------------------------------------------------------------

    def _read(self, name, empty):
        try:
            return json.loads((self.folder / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return empty

    def _write(self, name, value):
        path = self.folder / name
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)

    def save(self):
        self._write("learned.json", self.items)
        self._write("unanswered.json", self.unanswered)

    # -- the answers ---------------------------------------------------------

    def answers(self, lang=None):
        """The live answers (not deleted), in one language or all, newest first."""
        found = [i for i in self.items.values() if not i.get("deleted")
                 and (lang is None or i.get("lang") == lang_of(lang))]
        return sorted(found, key=lambda i: -i.get("t", 0))

    def find_item(self, question, lang):
        """The answer whose question is this one (said the same way), or None."""
        q = normalize(question)
        for item in self.answers(lang):
            if q in (normalize(x) for x in item["questions"]):
                return item
        return None

    def teach(self, question, answer, lang, always=False):
        """Learn that `question` is answered with `answer`. A question it
        already knows gets one more way of answering it. Returns the item."""
        question, answer = " ".join(question.split()), " ".join(answer.split())
        item = self.find_item(question, lang)
        if item:
            if answer not in item["answers"]:
                item["answers"].append(answer)
            item["always"] = item.get("always") or always
            item["t"] = self.clock()
        else:
            item = {"id": secrets.token_hex(4), "lang": lang_of(lang), "questions": [question],
                    "answers": [answer], "always": bool(always), "t": self.clock()}
            self.items[item["id"]] = item
        self.drop_unanswered(question, lang)
        self.save()
        return item

    def edit(self, item_id, questions=None, answers=None, always=None):
        item = self.items.get(item_id)
        if not item or item.get("deleted"):
            return None
        if questions is not None:
            item["questions"] = [q for q in (" ".join(x.split()) for x in questions) if q] or item["questions"]
        if answers is not None:
            item["answers"] = [a for a in (" ".join(x.split()) for x in answers) if a] or item["answers"]
        if always is not None:
            item["always"] = bool(always)
        item["t"] = self.clock()
        self.save()
        return item

    def forget(self, item_id):
        """Forget an answer. It is kept as a deletion, so your other devices
        forget it too."""
        if item_id not in self.items or self.items[item_id].get("deleted"):
            return False
        self.items[item_id] = {"id": item_id, "deleted": True, "t": self.clock()}
        self.save()
        return True

    def match(self, utterance, lang):
        """The learned answer to what was said: (item, slots), or (None, {}).
        Said the same way, near enough the same way, or fitting a question
        with slots."""
        said = normalize(utterance)
        if not said:
            return None, {}
        best, best_score = None, 0.0
        for item in self.answers(lang):
            for question in item["questions"]:
                pattern = _pattern(question)
                if pattern:
                    m = pattern.match(said)
                    if m:
                        return item, {k: v.strip() for k, v in m.groupdict().items()}
                    continue
                q = normalize(question)
                if q == said:
                    return item, {}
                score = difflib.SequenceMatcher(None, q, said).ratio()
                if score > best_score:
                    best, best_score = item, score
        return (best, {}) if best_score >= MATCH else (None, {})

    # -- sharing with the other devices ------------------------------------------

    def merge(self, values):
        """Take in the answers another device knows ({id: item}), the newest
        change of each winning. Returns True when anything changed here."""
        changed = False
        for item_id, item in (values or {}).items():
            if not isinstance(item, dict) or item.get("id") != item_id:
                continue
            mine = self.items.get(item_id)
            if mine is None or item.get("t", 0) > mine.get("t", 0):
                self.items[item_id] = item
                changed = True
        if changed:
            self.save()
        return changed

    # -- what nobody could answer ---------------------------------------------------

    def note_unanswered(self, utterance, lang):
        """Remember a question nobody could answer, to ask about it later."""
        u = " ".join((utterance or "").split())
        if len(u) < 3:
            return
        key = (normalize(u), lang_of(lang))
        for entry in self.unanswered:
            if (normalize(entry["utterance"]), entry["lang"]) == key:
                entry["count"] = entry.get("count", 1) + 1
                entry["t"] = self.clock()
                break
        else:
            self.unanswered.append({"id": secrets.token_hex(4), "utterance": u, "lang": key[1],
                                    "count": 1, "t": self.clock()})
        self.unanswered.sort(key=lambda e: -e["t"])
        del self.unanswered[KEEP_UNANSWERED:]
        self.save()

    def open_questions(self, lang):
        """The questions to ask about, most asked first, then newest."""
        found = [e for e in self.unanswered if e["lang"] == lang_of(lang)]
        return sorted(found, key=lambda e: (-e.get("count", 1), -e["t"]))

    def drop_unanswered(self, utterance=None, lang=None, entry_id=None):
        before = len(self.unanswered)
        key = normalize(utterance) if utterance else None
        self.unanswered = [e for e in self.unanswered
                           if not (e["id"] == entry_id
                                   or (key and normalize(e["utterance"]) == key and e["lang"] == lang_of(lang)))]
        if len(self.unanswered) != before:
            self.save()
            return True
        return False

    def clear_unanswered(self):
        self.unanswered = []
        self.save()
