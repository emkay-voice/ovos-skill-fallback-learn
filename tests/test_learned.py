"""Learning answers, finding them again, and sharing them."""
from ovos_skill_fallback_learn.learned import KEEP_UNANSWERED, Learned, fill, lang_of, normalize


def test_normalize_and_lang():
    assert normalize("  Hvad HEDDER katten?! ") == "hvad hedder katten"
    assert lang_of("da-DK") == "da" and lang_of("pt_BR") == "pt"


def test_teach_and_match(learned):
    item = learned.teach("hvad hedder katten", "Katten hedder Mis.", "da-DK")
    assert learned.match("Hvad hedder katten?", "da-DK") == (item, {})
    assert learned.match("hvad hedder katten så", "da-DK")[0] is item          # near enough
    assert learned.match("hvad hedder hunden i nabohuset", "da-DK") == (None, {})
    assert learned.match("hvad hedder katten", "en-US") == (None, {})          # another language


def test_one_question_more_answers(learned):
    first = learned.teach("godnat", "Sov godt.", "da")
    again = learned.teach("Godnat", "Drøm sødt.", "da")
    assert again is first and first["answers"] == ["Sov godt.", "Drøm sødt."]


def test_slots(learned):
    learned.teach("hvornår har {navn} fødselsdag", "Det ved jeg ikke, men {navn} er sød.", "da")
    item, slots = learned.match("hvornår har Emil fødselsdag", "da")
    assert slots == {"navn": "emil"}
    assert fill(item["answers"][0], {"navn": "Emil"}) == "Det ved jeg ikke, men Emil er sød."


def test_kept_on_disk(learned, tmp_path):
    learned.teach("hvad hedder katten", "Mis.", "da")
    learned.note_unanswered("hvornår kommer skraldebilen", "da")
    again = Learned(tmp_path, clock=learned.clock)
    assert again.match("hvad hedder katten", "da")[0]["answers"] == ["Mis."]
    assert again.open_questions("da")[0]["utterance"] == "hvornår kommer skraldebilen"


def test_forget_is_kept_as_a_deletion(learned):
    item = learned.teach("hvad hedder katten", "Mis.", "da")
    assert learned.forget(item["id"]) and not learned.forget(item["id"])
    assert learned.items[item["id"]]["deleted"] is True
    assert learned.match("hvad hedder katten", "da") == (None, {})


def test_merge_newest_wins(learned):
    item = learned.teach("hvad hedder katten", "Mis.", "da")
    older = dict(item, answers=["Gammelt svar."], t=item["t"] - 100)
    assert not learned.merge({item["id"]: older})
    newer = dict(item, answers=["Nyt svar."], t=item["t"] + 100)
    assert learned.merge({item["id"]: newer, "other": {"id": "other", "lang": "da", "questions": ["x"],
                                                        "answers": ["y"], "t": 1}})
    assert learned.items[item["id"]]["answers"] == ["Nyt svar."] and "other" in learned.items
    assert not learned.merge({"bad": {"id": "not-bad"}})                         # wrongly keyed: ignored
    gone = {"id": item["id"], "deleted": True, "t": item["t"] + 200}
    learned.merge({item["id"]: gone})
    assert learned.answers("da")[0]["id"] == "other"


def test_unanswered(learned):
    learned.note_unanswered("hvornår kommer skraldebilen", "da")
    learned.note_unanswered("hvad er wifi koden", "da")
    learned.note_unanswered("Hvornår kommer skraldebilen?", "da")
    learned.note_unanswered("ja", "da")                                          # too short
    questions = learned.open_questions("da")
    assert [q["utterance"] for q in questions] == ["hvornår kommer skraldebilen", "hvad er wifi koden"]
    assert questions[0]["count"] == 2
    learned.teach("hvornår kommer skraldebilen", "Om onsdagen.", "da")          # answered: off the list
    assert [q["utterance"] for q in learned.open_questions("da")] == ["hvad er wifi koden"]


def test_unanswered_are_capped(learned):
    for n in range(KEEP_UNANSWERED + 10):
        learned.note_unanswered(f"spørgsmål nummer {n}", "da")
    assert len(learned.unanswered) == KEEP_UNANSWERED


def test_edit(learned):
    item = learned.teach("hvad hedder katten", "Mis.", "da")
    learned.edit(item["id"], answers=["Mis.", " Missekat. "], always=True)
    assert item["answers"] == ["Mis.", "Missekat."] and item["always"] is True
    assert learned.edit("nope") is None


def test_one_word_is_not_kept(learned):
    learned.note_unanswered("hmm", "en")
    learned.note_unanswered("weather", "en")
    assert learned.open_questions("en") == []


def test_open_questions_grow_old(learned):
    learned.note_unanswered("when does the bin lorry come", "en")
    learned.clock.t += 31 * 86400
    assert learned.open_questions("en") == []


def test_found_without_the_question_words(learned):
    learned.teach("our dentist", "Your dentist is Dr Hansen.", "en", always=True, subject=True)
    prefixes = ["who is", "what is", "what's"]
    assert learned.match("who is our dentist", "en", prefixes)[0]["subject"] is True
    assert learned.match("who is our dentist", "en")[0] is None


def test_import_takes_the_newest(learned):
    item = learned.teach("good night", "Sleep well.", "en")
    old = dict(item, answers=["Old."], t=1.0)
    new = {"id": "n1", "lang": "en", "questions": ["hello"], "answers": ["Hi."], "t": 5.0}
    taken = learned.import_file({"emkayLearned": 1, "items": [old, new, {"bad": 1}, {"id": "x", "deleted": True}]})
    assert [i["id"] for i in taken] == ["n1"]
    assert learned.items[item["id"]]["answers"] == ["Sleep well."]
    assert learned.import_file([new], check=lambda i: False) == []
