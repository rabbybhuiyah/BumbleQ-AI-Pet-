# Bumble Q's Brain

Bumble Q is a talking robot pet made from an ordinary pan-tilt security camera.
Say "Bumble Q" and it answers in Bangla or English, turns its head to follow you,
tells you what it sees, and complains when you tap it on the head.

This repository is its brain: the pet itself, the eyes that recognise people and
things, and a dashboard that shows what it sees. Video is analysed on your own
computer. The dashboard gets counts and one still picture per camera; see
[Bumble Q, the robot pet](#bumble-q-the-robot-pet) for what a conversation sends out.

```
edge/pet     The pet: wake word, hearing, talking, head movement
edge/agent   Its eyes: camera → people and objects → live view and per-minute counts
api/         Its memory of the day: FastAPI + PostgreSQL
web/         The dashboard: my day, live view with watch spots, home settings
```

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
when someone arrives. A tap on its head gets a playful complaint: it listens for a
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

Speech is recognised locally. After the wake word, what was said and the names of
the objects in view go to DeepSeek, and the replies go to Microsoft Edge's online
voice service. Turning the head moves the picture, so zones on that camera stop matching.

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

The API tests need a PostgreSQL database (`TEST_DATABASE_URL`, default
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
