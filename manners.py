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

"""Good manners for what is taught: no swearing or slurs learned.

Anybody in the room can teach the assistant - also a child teaching it a
rude answer, which it would then say to everybody. What is taught is checked
against the word lists of ovos-good-manners-pipeline-plugin (foul language,
slurs, and the prefixes compounding languages swear with: "lortebil"), in
the language taught and always in English too. Without that plugin
installed nothing is checked: the lists are its, not copied here."""
import importlib.util
import re
from pathlib import Path

PACKAGE = "ovos_good_manners_pipeline_plugin"
_cache = {}


def _locale():
    try:
        spec = importlib.util.find_spec(PACKAGE)
    except (ImportError, ValueError):
        return None
    if not spec or not spec.origin:
        return None
    folder = Path(spec.origin).parent / "locale"
    return folder if folder.is_dir() else None


def _folder(base, lang):
    """The locale folder for `lang`: "da-DK" -> da-dk, else any da-*."""
    lang = (lang or "en-us").lower().replace("_", "-")
    exact = base / lang
    if exact.is_dir():
        return exact
    short = lang.split("-")[0]
    return next((d for d in sorted(base.iterdir()) if d.is_dir() and d.name.split("-")[0] == short), None)


def _phrases(folder, name):
    try:
        lines = (folder / f"{name}.voc").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return [p.strip().lower() for line in lines if line.strip() and not line.lstrip().startswith("#")
            for p in line.split("|") if p.strip()]


def _patterns(lang):
    """(whole-phrase pattern, prefix pattern) for one language, cached."""
    base = _locale()
    if base is None:
        return None, None
    key = (str(base), lang)
    if key not in _cache:
        folder = _folder(base, lang)
        words, prefixes = [], []
        if folder is not None:
            words = _phrases(folder, "foul_language") + _phrases(folder, "slurs")
            prefixes = _phrases(folder, "foul_prefixes")
        words = sorted(set(words), key=len, reverse=True)
        prefixes = sorted(set(prefixes), key=len, reverse=True)
        _cache[key] = (
            re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, words)) + r")(?!\w)") if words else None,
            re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, prefixes)) + r")\w*") if prefixes else None)
    return _cache[key]


def available():
    """Whether there are word lists to check with."""
    return _locale() is not None


def is_rude(text, lang):
    """Whether `text` holds swearing or a slur - in `lang` or in English."""
    text = (text or "").lower()
    for code in dict.fromkeys([lang, "en-us"]):
        words, prefixes = _patterns(code)
        if (words and words.search(text)) or (prefixes and prefixes.search(text)):
            return True
    return False
