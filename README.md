# <img src='https://raw.githubusercontent.com/emkay-voice/ovos-skill-fallback-learn/main/icon.png' card_color='#00695C' width='50' height='50' style='vertical-align:bottom'/> Teach me

**Teach the assistant answers.** It remembers what nobody could answer and asks you about it later,
and what you teach one device, your others know too. Made for [Emkay](https://emkay.ai), works on any
OpenVoiceOS.

Built on the idea of [ovos-fallback-learn](https://github.com/OVOSHatchery/ovos-fallback-learn) by
JarbasAI, written fresh: the answers are kept as data (never as files in the skill's own folder, which
may not be writable), in every language, shared through My Emkay, and they open in Emkay Blocks.

## Examples

```
"the answer to what's the cat called is Whiskers"
"when I say good night, you say sleep well"
"if someone asks where are the spare keys, the answer is in the blue bowl"
"always: when I say hello, you say hi there"       "always" - see below
"remember that our dentist is Dr Hansen"           then "who is our dentist?"
"that's wrong"                                     right after an answer - see below
"let's learn"                                      it asks about what it couldn't answer
"what have you learned?"
"forget the answer to what's the cat called"

"svaret på hvad hedder katten er Mis", "når jeg siger godnat, så siger du sov godt",
"husk at vores tandlæge er Hansen", "det er forkert",
"lad os lære", "hvad har du lært?", "glem svaret på hvad hedder katten"      (Danish)
```

Teach the same question again with another answer, and it has both – and picks one each time.

## Where learned answers come in

**Last.** A learned answer is tried right before "I don't understand" (a fallback at priority 95), so it
only fills the holes: it never takes a question from a skill that can answer it. Say **"always"** when
you teach it (or tick *Always* in the control panel), and the question becomes this skill's own intent
– then it wins, also over other skills.

"Always" never takes the things that must always work: *stop*, the wake word, going offline or online,
*"what happened?"* (the list is in each language's `learn.json`, `words.protected`). Taught with
"always", such a question is still learned - as an ordinary answer.

What is said is matched the same way it was taught, near enough the same way, or with slots: teach
*"when is {name}'s birthday"* in the control panel, and *"{name}"* in the answer is filled in.

## Remember this

*"Remember that our dentist is Dr Hansen"*, *"husk at nummeret til forsikringen er 1234 5678"*: a fact,
said back from the assistant's side (*"Your dentist is Dr Hansen."*) and found again however it is
asked - *"who is our dentist?"*, *"hvem er vores tandlæge?"* - by leaving out the language's question
words. Something remembered is always this skill's: nothing else knows it, and a search must not get
there first. Remember it again, and the new answer takes the old one's place.

What has been learned is never thrown away, however seldom it is asked - once a year is exactly when
the dentist's name matters.

## That's wrong

Say *"that's wrong"* right after an answer (within two minutes), and it asks: *"What's the right
answer to who is our dentist?"* - and from then on that is the answer, always. A learned answer that
was wrong gets the new one in its place.

## Good manners

Anybody in the room can teach it - also a child teaching it something rude, which it would then say to
everybody. Nothing with swearing or slurs is learned (by voice, in the control panel, or from a file):
the word lists are [ovos-good-manners-pipeline-plugin](https://github.com/OpenVoiceOS/ovos-good-manners-pipeline-plugin)'s,
in the language taught and always in English too. Without that plugin installed, nothing is checked.

## Let's learn

Every question nobody could answer is remembered (on this device only, the last 100, for 30 days; not a
single word, which is mostly something misheard; switch it off in the control panel). It notices that from the bus –
no skill took the question, or only *"I don't understand"* did – so as a fallback it only steps in when it
has a learned answer, and the normal *"I don't understand"* is still said. *"Let's learn"* goes through them – the ones asked most first – and asks: *"Earlier
someone asked: when does the bin lorry come. What should I answer?"* Answer it, say *"skip"*, *"forget
it"*, or *"stop"*.

## On all your devices

With [My Emkay](https://github.com/emkay-voice/ovos-PHAL-plugin-sync) what you teach one Emkay, your
others know too – and what you forget, they forget. Each answer is shared on its own
(`ovos.sync.set`, the skill id as `ns`), the newest change winning. Without the sync plugin the skill
just remembers on the one device, and when the device joins others, what it learned comes along.

The questions nobody could answer stay on the device they were asked on.

## Make it a skill – Emkay Blocks

The control panel's **Download for Emkay Blocks** gives a project file: open it at
[blocks.emkay.ai](https://blocks.emkay.ai) → *Skill* → *Open*, and every learned answer is a *"When
someone asks … the answer is …"* block, with all the ways of asking it. Change it, add to it, give it a
picture or a sound – and you have made a skill of your own.

## Settings

In the control panel (*Teach me*, under Everyday): teach an answer by typing, change or forget what it
has learned, answer what nobody could answer, download for Emkay Blocks, and:

- **Keep what it knows** – download everything it has learned as a file (JSON) to save, move or bring
  back later, or as a page to print (PDF) and put in the drawer. **Bring it back** uploads such a file
  again (the newest version of each answer wins).
- **Remember what nobody could answer** – on by default.
- **Questions per "let's learn"** – 5.

**Time to think** (`answer_seconds`, 60 seconds): your answer is heard without the wake word
while you work it out – the listener's hybrid mode, through [ovos-patient-listening](https://github.com/emkay-voice/ovos-patient-listening). After a quiet while it says "take your time", then "are you
still there?".

## For developers

On the bus (each answered as `<type>.response`), all under `ovos.fallback_learn.`: `answers`,
`questions`, `teach` `{question, answer, always}`, `answer` `{id, answer}` (an unanswered question),
`edit` `{id, questions?, answers?, always?}` (several separated by " · "), `forget` `{id}`, `skip`
`{id}`, `clear`, `export` → `{data: base64 project file, count}`, `export_json` and `export_pdf` →
`{data: base64, count}`, `import` (the control panel's upload, in parts).

It starts no threads and never waits for the bus (Emkay runs in a browser, where neither works): My
Emkay's answer comes as a message. It listens to `recognizer_loop:utterance` and `speak` only to know
which answer *"that's wrong"* is about.

The data is in the skill's data folder: `learned.json` and `unanswered.json`.

## Languages

Catalan, Danish, Dutch, English, French, Galician, German, Italian, Norwegian (bokmål), Portuguese
(Brazil and Portugal), Spanish, Swedish and Basque. Everything except English and Danish is machine
translated and only loosely read through by a native Dane – corrections are very welcome.

## Category

**Productivity**

## Tags

#learning #answers #fallback #family #emkay

## Questions and ideas

Ask, share an idea or show what you made in [Store & Skills](https://github.com/orgs/emkay-voice/discussions/categories/store-skills) in Emkay's discussions – reading needs no account. Something that doesn't work goes in this repo's [issues](https://github.com/emkay-voice/ovos-skill-fallback-learn/issues).

## License

Apache-2.0. Made by [emkay-voice](https://github.com/emkay-voice), maintained by Andreas Lorensen.

The idea comes from [ovos-fallback-learn](https://github.com/OVOSHatchery/ovos-fallback-learn) by
JarbasAI (Apache-2.0).
