# Bumble Q's Brain

Bumble Q is a talking robot pet made from an ordinary pan-tilt security camera.
Say "Bumble Q" and it turns to you, says "Assalamu alaikum!" and listens. It understands
Bangla and English, answers in English, follows you with its head, tells you what it sees, and
complains when you tap it on the head.

This repository is its brain: the pet itself, the eyes that recognise people and
things, and a dashboard that shows what it sees. Video is analysed on your own
computer. The dashboard gets counts and one still picture per camera; see
[Bumble Q, the robot pet](#bumble-q-the-robot-pet) for what a conversation sends out.

```
edge/pet     The pet: hearing, talking, memory, moods, head movement
edge/agent   Its eyes: camera → people and objects → live view and per-minute counts
api/         Its memory of the day: FastAPI + PostgreSQL
web/         The dashboard: my day, live view with watch spots, home settings
```

**Contents:** [Run it](#run-it) · [Camera](#imou-camera-local-rtsp) · [The pet](#bumble-q-the-robot-pet) ·
[How a talk works](#how-a-talk-works) · [Problems](#when-something-is-wrong) · [Tests](#tests) · [Metrics](#how-the-metrics-are-defined)

## Run it

```bash
docker compose up --build
```

```bash
docker compose exec api python -m scripts.seed_demo
```

Open http://localhost:3000 and sign in with the login the seed prints. The seed
writes **synthetic** history so the charts are not empty, and prints a device token.

To add real measurements from a video (run from `edge/`, Python 3.11+):

```bash
pip install -r requirements.txt
```

To use the local webcam directly, set the source to `webcam://<index>`
(OpenCV device index; on Windows DirectShow — probe indices with
`python -c "import cv2;print([i for i in range(5) if cv2.VideoCapture(i, cv2.CAP_DSHOW).isOpened()])"`).
Point a camera at it on the command line:

```bash
python -m agent.main --config samples/config.json --video cam-1=webcam://1 --print
```

or set the camera's stream URL to `webcam://1` in the dashboard and run the agent
against the cloud (`--api ... --token ...`).

```bash
mkdir -p models && curl -L -o models/yolox_s.onnx https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_s.onnx
```

```bash
python -m agent.main --api http://localhost:8000 --token DEVICE_TOKEN --video CAMERA_ID=clip.mp4 --end-now
```

Without `--video`, the agent reads each camera's RTSP address from the cloud
configuration. `python -m agent.main --config samples/config.json --video cam-1=clip.mp4 --print`
runs fully offline and prints the buckets.

### Imou camera (local RTSP)

The agent must be able to reach the camera on the local network. Imou cameras
that support RTSP generally use this address:

```
rtsp://admin:SAFETY_CODE@CAMERA_IP:554/cam/realmonitor?channel=1&subtype=0
```

- `SAFETY_CODE` is usually printed on the camera's label. Percent-encode any
  special characters (`@` becomes `%40`).
- `CAMERA_IP` is shown by your router; reserve it there so it does not change.
- `subtype=0` is the main stream, `subtype=1` the lower-resolution one.
- Support varies by model (battery cameras often have no RTSP), and some models
  need RTSP or ONVIF switched on in the Imou Life app first.

Check the stream from `edge/`. Keep the quotes: the address contains `&`.

```bash
python -c "import cv2,sys; ok,f=cv2.VideoCapture(sys.argv[1]).read(); print('OK' if ok else 'FAILED', f.shape if ok else '')" "RTSP_URL"
```

```bash
python -m agent.main --config samples/config.json --video "cam-1=RTSP_URL" --print
```

Then save the address as the camera's stream URL in the dashboard's store settings
and run the agent with `--api` and `--token`. Never commit the address: it
contains the camera's password.

### Live view

The camera page shows live video with a named box around each person and everyday object (80 kinds). It comes
straight from the agent (`--live-port`, default 8090, `0` turns it off) and only
works in a browser on the computer running the agent; it is not uploaded, and
people are not blurred in it. A local webcam can only be opened once, so
`webcam://` sources may have no live view while they are being analysed.

### Bumble Q, the robot pet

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

Run from `edge/`, with the agent above running:

```bash
pip install -r requirements-pet.txt
```

```bash
python -m pet.config
```

```bash
python -m pet.main
```

**Starting everything (Windows).** `start-bumble-q.ps1` starts Docker, the dashboard, the agent and the
pet, and leaves alone what runs already. Closing its window stops the agent and the pet it started.

**Live view and camera controls.** *Live view* in the dashboard shows 1, 4 or 9 cameras at once. Pick one to
steer it, follow people, talk and listen, sound a siren (played through the camera's speaker), choose night
vision or switch on privacy mode; it offers only what the camera says it can do. Privacy mode closes picture and
sound for the dashboard, the counting and the pet, turns the lens down, and stays on after a restart. The controls
run in the edge agent and answer only a dashboard page on the same computer, for someone signed in who may
control that camera. The pet and the dashboard take turns at the speaker, because two connections jam it.

#### How a talk works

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

**Taking turns.** It waits up to 2.5 s before it opens its speaker if you are still talking, and joins a sentence you went on with to its
beginning. It listens for 45 seconds after each answer without needing its name. While it speaks, only its name or
"stop" silences it at once. For anything else that it answers it first finishes its sentence; talk that is not meant for it, noise and
its own voice change nothing. **That needs a second microphone** (`PET_MIC`, see below): some cameras, such as the
Imou this was made with, turn their own microphone off while the speaker plays.

**Manners and character** are written in `PERSONA` in `brain.py`: where it comes from, what it loves, whom it likes, its faith and its
humour. Greetings and other fixed lines are at the top of `main.py`, and are made once at the start so that they come out at once.

**Curiosity and sleep.** It asks about a sound or a movement at most once a minute, and stops after three questions without an answer. When
nobody was seen or heard for two minutes it falls asleep and stays quiet until someone appears or speaks.

**Hearing.** It drops what is its own voice coming back late. Speech that could
be English or Bangla is written down both ways, and the surer one counts. For a better microphone than the camera's, put its address in
`edge/.env` as `PET_MIC=...` (any sound stream ffmpeg can open, such as one from a Raspberry Pi); taps are still heard on the camera.

**Measuring the camera.** With Bumble Q closed, `python -m pet.measure` finds out whether the head obeys low and changing speeds and how
late the pet's voice comes back. A head with a single speed, like the Imou's, or one that was not measured, makes plain single moves instead of gliding. `python -m pet.measure button` also tells what the call button does.

**People.** It asks somebody new for their name, says it back, and asks whether it may remember their face and voice. Only after a yes are
they kept, in `edge/pet-people.json` and `edge/pet-faces.json`, as numbers and never as pictures or sound, and not in git. A voice gets the name of a face only when
that face was alone in view several times. It can be wrong, and a photo can fool it, so never use it as a lock.
Run `python -m pet.faces` once for the two face models (39 MB).

**Memory.** What you teach it is kept in `edge/pet-memory.json`, and short summaries of past talks in `edge/pet-talks.json`. A fact belongs to a person or to
the home; private ones are only told to that person, alone. "What do you know about me?", "Forget that" and "Forget me" work by voice.
Your words go to DeepSeek with the few memories that fit the moment, so do not teach it secrets. The memory from before people had
records is copied to `edge/pet-memory.before-people.json` the first time it changes.

Something said once in a chat is kept for 24 hours; said again, confirmed ("remember that ...") or typed on the page, it stays. What was heard badly
waits under "Not sure I heard right" and goes after 30 days, and memories that disagree are shown side by side to choose from. Neither
unsure nor replaced memories are sent to DeepSeek. What it sees and does goes to `edge/pet-events.sqlite` instead. Times and limits can be changed in
`edge/pet-memory-rules.json`, see `pet/rules.py`. To move older memories over, run `python -m pet.migrate` in `edge` to see what would
change, and again with `--apply` while the pet is asleep; it makes a backup first.

**Raspberry Pi.** `start-bumble-q.ps1` also keeps `link-pi.cmd` running, which connects a dashboard on a Pi whenever it is switched on. It needs an SSH key.
Set `BUMBLE_PI=user@address` in `edge/.env` for another Pi, or `BUMBLE_PI=off` for none.

**Moods.** Touch and conversation make it happy; an arrival, a new thing in view or
movement after a nap makes it alert, then curious; five minutes with nothing happening,
or two with nobody around, makes it sleepy. The mood changes its voice, its words and how often it moves by itself.

A loud scolding makes it cry and sulk until someone is kind to it or a minute and a half has passed.

The **Bumble Q** page of the dashboard is its own: its face and mood live, a chat, tricks, head moves, what it sees,
its memories and faces, and its habits (saved in `edge/pet.json`). It talks straight to the pet on port 8091 of this
computer, and only for someone signed in; changing anything needs the owner. **Guest view** hides the camera, talk, memories
and faces while you show it to someone.

**Habits** live in `edge/pet.json` (optional, applied within seconds, no restart):

```json
{"idle_motion": true, "chatty": true, "fidget_every": 6, "chat_every": 75, "sounds": true, "sleepy_after": 300, "happy_for": 90, "tap_shift": 0.2}
```

When it sees someone and nobody has spoken for a while, it says something by itself
(`chatty`, about every `chat_every` seconds); after three remarks without an answer it
waits until someone talks to it, touches it or arrives.

`tap_shift` is how far a tap must move the picture, in 480ths of its width. The log
says how far each knock moved it; set the value just under what your taps reach.

**For a settings panel:** `http://127.0.0.1:8091/state.json` (`--status-port`) gives the
mood, a matching light colour and the settings in use, to this computer only.

Not possible or not built: the camera offers no way to control its own LED and has no
touch sensor (hence the knock-and-shake check).

Speech is recognised locally. When it starts a chat itself, what it remembers, its mood, the names of the
objects in view and where the person is go to DeepSeek. With what was said go a label for the voice, what it remembers, its mood, the names of
the objects in view and roughly where the nearest person is go to DeepSeek, and the replies go to Microsoft Edge's online
voice service. Turning the head moves the picture, so zones on that camera stop matching.

### When something is wrong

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

## Tests

```bash
cd edge && pytest
```

```bash
cd api && pytest
```

```bash
cd web && node e2e/smoke.mjs
```

`edge` needs no camera, microphone or API key: they are stood in for. The API tests need a PostgreSQL database (`TEST_DATABASE_URL`, default
`postgresql+psycopg://rv:rv@localhost:5432/retail_vision_test`). The smoke test
needs the stack running with the demo seed loaded.

## How the metrics are defined

All metrics use a person's foot point (bottom centre of the detection box).

| Zone | Metric | Definition |
|---|---|---|
| Counting line | `in`, `out` | Crossings per minute. "In" is the right-hand side walking from the line's first point to its second; the editor shows the arrow. |
| Area | `occupancy_avg`, `occupancy_peak` | People inside for at least 1 s, averaged and maxed over the minute. |
| Area | dwell | Time between entering and leaving, per visit. |
| Queue | same as area | Only people who stay at least 3 s count; dwell is the wait time. |
| Camera | heatmap | Foot points on a 64×36 grid, per hour. |

## Not built yet

Alerts, live-camera hardening (multi-camera load, device install package),
self-serve billing, invitations and the marketing site are later phases.
The person detector is YOLOX-s (Apache-2.0); the weights are downloaded, not committed.
