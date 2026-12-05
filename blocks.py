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

"""What has been learned, as a project for Emkay Blocks.

Emkay Blocks (blocks.emkay.ai → Open) opens the file this makes: one
"When someone asks … the answer is …" block per learned answer, with all the
ways of asking it - the first step from teaching the assistant to making a
skill of your own."""
import base64
import json


def lang_tag(lang):
    """Blocks' language tags: "da-DK", "en-US", "pt-BR"."""
    parts = (lang or "en-US").replace("_", "-").split("-")
    return parts[0].lower() + ("-" + parts[1].upper() if len(parts) > 1 else "")


def _sentences(questions, tag):
    """The ways of asking, as a chain of sentence blocks."""
    chain = None
    for question in reversed(questions):
        block = {"type": "emkay_sentence", "data": json.dumps({tag: question}, ensure_ascii=False)}
        if chain:
            block["next"] = {"block": chain}
        chain = block
    return chain


def project(items, lang, texts):
    """The learned answers (in one language) as an Emkay Blocks project file,
    base64 in "data" for the control panel's download, and how many."""
    tag = lang_tag(lang)
    blocks = []
    for n, item in enumerate(items):
        answer = item["answers"][0]
        block = {"type": "emkay_when_asked", "data": json.dumps({tag: answer}, ensure_ascii=False),
                 "fields": {"TEXT": answer}, "x": 30, "y": 30 + n * 150}
        chain = _sentences(item["questions"], tag)
        if chain:
            block["inputs"] = {"SENTENCES": {"block": chain}}
        blocks.append(block)
    file = {"emkayBlocks": 1, "title": texts["title"], "description": texts["description"],
            "langs": [tag], "workspace": {"blocks": {"languageVersion": 0, "blocks": blocks}}, "tidy": True}
    raw = json.dumps(file, ensure_ascii=False, indent=1).encode("utf-8")
    return {"data": base64.b64encode(raw).decode("ascii"), "count": len(items)}
