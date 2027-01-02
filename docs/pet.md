[Back to the README](../README.md)

# Bumble Q, the robot pet

`edge/pet` turns an ONVIF pan-tilt camera with a speaker into a talking pet. Say
"Bumble Q" to talk to it; it looks at you while you talk and introduces itself
when someone arrives. A tap on its head is a phone call: one and it answers, two and it
complains, three and it hangs up and sulks until someone says sorry. It listens for a
short knock and checks that its own picture shook at the same moment (the agent's
live view on this computer), so a clap or a sharp word does not count, and "stop"
or "চুপ করো" sends it back to waiting for its wake word. The first start downloads
about 3.2 GB of speech models.

Several people can talk with it, for example in a word game: it tells voices apart on this
computer and forgets them when it stops. A voice needs about a second of speech to be learned,
so let each player start with a sentence such as "Bumble Q, my name is Claude" rather than a
single word. A voice it is not sure of is treated as unclear, not guessed.

Run from `edge/`, with the [agent](../README.md#quick-start) running:

```bash
pip install -r requirements-pet.txt
```

```bash
python -m pet.config
```

`pet.config` asks for the keys and saves them in `edge/.env`; [`edge/.env.example`](../edge/.env.example) lists every setting.

```bash
python -m pet.main
```

## Starting everything (Windows)

`start-bumble-q.ps1` starts Docker, the dashboard, the agent and the
pet, and leaves alone what runs already. Closing its window stops the agent and the pet it started.

## How a talk works

```
you pause ──► words (on this computer) ──► DeepSeek ──► voice (Edge TTS) ──► the camera's speaker
```

Each step starts before the one in front of it is finished:

| Step | How it saves time | Code |
|---|---|---|
| Hearing | Words are looked at after 0.12 s of silence, while the 0.4 s that end a phrase still run. The slow first step of the recogniser runs once, not twice. | `ears.py` |
| Thinking | The first sentence, or a clause of it, is spoken while the rest is still being written. | `brain.py` |
| Speaking | The voice is fetched while the speaker is still being opened, and the silence in front of it is left out. The voice itself is not changed. | `turns.py`, `voice.py` |

Measured on an RTX 3060 with recorded test sentences, from the last spoken word to the written words: English about 0.5 s (1.2 s before),
Bangla 1.1 to 1.9 s (about 1.3 s before, so no faster yet). DeepSeek's first sentence took 0.6 to 0.7 s and the voice about 1 s, so an answer begins after roughly two seconds, plus the delay of the camera itself.

## Taking turns

It waits up to 2.5 s before it opens its speaker if you are still talking, and joins a sentence you went on with to its
beginning. It listens for 45 seconds after each answer without needing its name. While it speaks, only its name or
"stop" silences it at once. For anything else that it answers it first finishes its sentence; talk that is not meant for it, noise and
its own voice change nothing. **That needs a second microphone** (`PET_MIC`, see below): some cameras, such as the
Imou this was made with, turn their own microphone off while the speaker plays.

## Manners and character

These are written in `PERSONA` in `brain.py`: where it comes from, what it loves, whom it likes, its faith and its
humour. Greetings and other fixed lines are at the top of `main.py`, and are made once at the start so that they come out at once.

## Curiosity and sleep

It asks about a sound or a movement at most once a minute, and stops after three questions without an answer. When
nobody was seen or heard for two minutes it falls asleep and stays quiet until someone appears or speaks.

## Hearing

It drops what is its own voice coming back late. Speech that could
be English or Bangla is written down both ways, and the surer one counts. For a better microphone than the camera's, put its address in
`edge/.env` as `PET_MIC=...` (any sound stream ffmpeg can open, such as one from a Raspberry Pi); taps are still heard on the camera.

## Measuring the camera

With Bumble Q closed, `python -m pet.measure` finds out whether the head obeys low and changing speeds and how
late the pet's voice comes back. A head with a single speed, like the Imou's, or one that was not measured, makes plain single moves instead of gliding. `python -m pet.measure button` also tells what the call button does.

## People

It asks somebody new for their name, says it back, and asks whether it may remember their face and voice. Only after a yes are
they kept, in `edge/pet-people.json` and `edge/pet-faces.json`, as numbers and never as pictures or sound, and not in git. A voice gets the name of a face only when
that face was alone in view several times. It can be wrong, and a photo can fool it, so never use it as a lock.
Run `python -m pet.faces` once for the two face models (39 MB).

## Memory

What you teach it is kept in `edge/pet-memory.json`, and short summaries of past talks in `edge/pet-talks.json`. A fact belongs to a person or to
the home; private ones are only told to that person, alone. "What do you know about me?", "Forget that" and "Forget me" work by voice.
Your words go to DeepSeek with the few memories that fit the moment, so do not teach it secrets. The memory from before people had
records is copied to `edge/pet-memory.before-people.json` the first time it changes.

Something said once in a chat is kept for 24 hours; said again, confirmed ("remember that ...") or typed on the page, it stays. What was heard badly
waits under "Not sure I heard right" and goes after 30 days, and memories that disagree are shown side by side to choose from. Neither
unsure nor replaced memories are sent to DeepSeek. What it sees and does goes to `edge/pet-events.sqlite` instead. Times and limits can be changed in
`edge/pet-memory-rules.json`, see `pet/rules.py`. To move older memories over, run `python -m pet.migrate` in `edge` to see what would
change, and again with `--apply` while the pet is asleep; it makes a backup first.

## Raspberry Pi

`start-bumble-q.ps1` also keeps `link-pi.cmd` running, which connects a dashboard on a Pi whenever it is switched on. It needs an SSH key,
and `BUMBLE_PI=user@address` in `edge/.env`; without that line there is no Pi link.

## Moods

Touch and conversation make it happy; an arrival, a new thing in view or
movement after a nap makes it alert, then curious; five minutes with nothing happening,
or two with nobody around, makes it sleepy. The mood changes its voice, its words and how often it moves by itself.

A loud scolding makes it cry and sulk until someone is kind to it or a minute and a half has passed.

The **Bumble Q** page of the dashboard is its own: its face and mood live, a chat, tricks, head moves, what it sees,
its memories and faces, and its habits (saved in `edge/pet.json`). It talks straight to the pet on port 8091 of this
computer, and only for someone signed in; changing anything needs the owner. **Guest view** hides the camera, talk, memories
and faces while you show it to someone.

## Habits

Habits live in `edge/pet.json` (optional, applied within seconds, no restart):

```json
{"idle_motion": true, "chatty": true, "fidget_every": 6, "chat_every": 75, "sounds": true, "sleepy_after": 300, "happy_for": 90, "tap_shift": 0.2}
```

When it sees someone and nobody has spoken for a while, it says something by itself
(`chatty`, about every `chat_every` seconds); after three remarks without an answer it
waits until someone talks to it, touches it or arrives.

`tap_shift` is how far a tap must move the picture, in 480ths of its width. The log
says how far each knock moved it; set the value just under what your taps reach.

## For a settings panel

`http://127.0.0.1:8091/state.json` (`--status-port`) gives the
mood, a matching light colour and the settings in use, to this computer only.

Not possible or not built: the camera offers no way to control its own LED and has no
touch sensor (hence the knock-and-shake check).

## What leaves your computer

Speech is recognised locally. What was said goes to DeepSeek, with a label for the voice, what it remembers,
its mood, the names of the objects in view and roughly where the nearest person is. When it starts a chat itself, the same goes without your
words. Its replies go to Microsoft Edge's online voice service. Turning the head moves the picture, so zones on that camera stop matching.

## Make it yours

Bumble Q still has its first family written into it: it calls its owner Rabby. To give it yours, change:

- `PERSONA` in `edge/pet/brain.py`: its story, its owner and friends, its faith and its humour.
- The fixed lines at the top of `edge/pet/main.py`, such as what it says when it misses its owner.
- `aliases` in `edge/pet-memory-rules.json`: other spellings of a name that speech recognition may write.
- The city in `edge/pet/salat.py` for prayer reminders (Dhaka by default).

- Its favourite people: copy `edge/pet-family.example.json` to `edge/pet-family.json` and write your own in it. Git ignores that
  file, so your family stays on your computer.

Moving the rest into a settings file would be a good first contribution.

## When something is wrong

The pet writes what it does to `edge/pet.log`.

| In the log | What it means |
|---|---|
| `the better microphone lost` | The second microphone cannot be reached: check that its computer is on and that the address in `PET_MIC` is right. Until then only the camera's microphone is used, and nobody can interrupt the pet. |
| `no picture from the camera` | The edge agent or the camera is off, or privacy mode is on. |
| `could not turn the head` | The camera did not answer; it tries again at the next movement. |
| `the voice service failed` | Edge TTS did not answer; it is asked again. |
| `DeepSeek did not answer` | No internet, a refused API key, or no credit; the line says which. |
| `(not sure enough to listen to it while it talks)` | It heard something while it spoke, and took it for noise. |
| `(heard itself)` | Its own voice came back through the microphone and was ignored. |
