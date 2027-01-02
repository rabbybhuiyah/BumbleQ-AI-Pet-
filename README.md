<p align="center">
  <img src="docs/banner.png" alt="Bumble Q: an open-source talking robot pet, made from an ordinary security camera" width="100%">
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache%202.0-0f6cbd" alt="License: Apache 2.0"></a>
  <img src="https://img.shields.io/badge/python-3.11%20to%203.14-0f6cbd" alt="Python 3.11 to 3.14">
  <img src="https://img.shields.io/badge/dashboard-Next.js-0f6cbd" alt="Dashboard made with Next.js">
  <a href="CONTRIBUTING.md"><img src="https://img.shields.io/badge/pull%20requests-welcome-0e700e" alt="Pull requests welcome"></a>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/pet.md">The pet</a> ·
  <a href="docs/cameras.md">Cameras</a> ·
  <a href="docs/pet.md#make-it-yours">Make it yours</a> ·
  <a href="CONTRIBUTING.md">Contribute</a>
</p>

Say "Bumble Q" and he turns to you, says "Assalamu alaikum!" and listens. He is a small robot puppy with no robot parts of his own: his
eyes, ears, voice and neck are a pan-tilt security camera, and his brain is this repository, running on your computer.

## What he can do

- **Talk with you.** He understands Bangla and English and answers in English. He waits for you to finish before he answers. With a second
  microphone you can also stop him in the middle of a sentence by saying his name.
- **Look at you.** He turns his head to the person who is speaking and follows them around the room.
- **Know you.** He learns faces and voices by name, and keeps them only after you say yes.
- **Remember.** What you teach him belongs to a person or to the home, and "Forget me" works by voice.
- **Feel.** He has moods, sulks when he is scolded, complains when you tap him on the head, and falls asleep when everybody leaves.
- **Show you his day.** A dashboard has live video, camera controls, his memories, and counts of people over time.

## How it works

```mermaid
flowchart TB
  C["Camera: hears and sees you"] --> E["Hearing<br/>faster-whisper"]
  C --> S["Sight<br/>YOLOX"]
  E --> B["Brain<br/>DeepSeek"]
  S --> B
  S --> D["Dashboard<br/>FastAPI and Next.js"]
  M[("Memory")] <--> B
  B --> V["Voice<br/>Edge TTS"]
  S --> H["Head movement"]
  V --> A["Camera: answers and turns to you"]
  H --> A
```

Hearing, sight, faces, voices and memory stay on your computer. Your words, with the few memories that fit the moment, go to DeepSeek, and
his replies go to Microsoft's voice service. [What leaves your computer](docs/pet.md#what-leaves-your-computer) has the details.

| Folder | What is in it |
|---|---|
| [`edge/pet`](edge/pet) | The pet: hearing, talking, memory, moods, head movement |
| [`edge/agent`](edge/agent) | His eyes: people and objects, live view and counts per minute |
| [`api`](api) | The dashboard's server: FastAPI and PostgreSQL |
| [`web`](web) | The dashboard: Next.js |

## What you need

| For | You need |
|---|---|
| The dashboard | Docker |
| The eyes | Python 3.11 to 3.14 (3.12 is tested; 3.15 does not work yet) and a webcam, a video file or an RTSP camera |
| The talking pet | An ONVIF pan-tilt camera with a speaker, and a [DeepSeek API key](https://platform.deepseek.com/) (paid by use) |

It was made and measured with an Imou camera on Windows with an NVIDIA RTX 3060. Other cameras and systems may
work but are not tested yet; reports are welcome. You can work on most of the code without a camera, because the tests stand in for it.

## Quick start

**1. Get the code and start the dashboard.**

```bash
git clone https://github.com/rabbybhuiyah/bumble-q.git
cd bumble-q
docker compose up --build -d
docker compose exec api python -m scripts.seed_demo
```

Open http://localhost:3000 and sign in with the login the seed prints. The seed
writes **synthetic** history so the charts are not empty. Keep the camera ID and the device token it prints.
The API listens on port 8010.

Before real use, set `SECRET_KEY` to a long random value: it encrypts the cameras' addresses. The database password in
`docker-compose.yml` is for a computer of your own, not for a server on the internet.

**2. Install the eyes** and download the detector (36 MB). Keep the name `.venv`: the Windows launcher looks for it. Python 3.15 is
too new for one of the packages, so name the version as below.

On Windows, in PowerShell:

```powershell
cd edge
py -3.12 -m venv .venv
Set-ExecutionPolicy -Scope Process RemoteSigned -Force
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
mkdir models
curl.exe -L -o models/yolox_s.onnx https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_s.onnx
```

On Linux or macOS:

```bash
cd edge
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
mkdir -p models
curl -L -o models/yolox_s.onnx https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_s.onnx
```

Run the next steps in the same window, from `edge/`.

**3. Try them on a video or a webcam.** This runs offline and prints the counts. Use any video of your own as `clip.mp4`; only people who stand
inside a zone of `samples/config.json` are counted:

```bash
python -m agent.main --config samples/config.json --video cam-1=clip.mp4 --print
```

For a webcam use `cam-1=webcam://0`, where the number is the OpenCV device index. On Windows this lists the ones that open:

```bash
python -c "import cv2;print([i for i in range(5) if cv2.VideoCapture(i, cv2.CAP_DSHOW).isOpened()])"
```

**4. Send the counts to the dashboard:**

```bash
python -m agent.main --api http://localhost:8010 --token DEVICE_TOKEN --video CAMERA_ID=clip.mp4 --end-now
```

Without `--video`, the agent reads each camera's address, RTSP or `webcam://`, from the dashboard's settings.

**5. Wake Bumble Q.** Save your camera's address in the dashboard ([how to find it](docs/cameras.md)), then, with the agent running:

```bash
pip install -r requirements-pet.txt
python -m pet.config
python -m pet.main
```

`pet.config` asks for your keys. The first start downloads about 3.2 GB of speech models. From then on, this starts everything at once on
Windows, from the main folder:

```powershell
powershell -ExecutionPolicy Bypass -File start-bumble-q.ps1
```

## Learn more

- [The pet](docs/pet.md): how a talk works, memory, people, moods, settings, and what to do when something is wrong
- [Cameras](docs/cameras.md): finding the address, live view and controls
- [Metrics](docs/metrics.md): how the counts are defined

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
needs Playwright (`npm install --no-save playwright`, then `npx playwright install chromium`), the stack running with the demo seed loaded, and the password the seed printed in `DEMO_PASSWORD`.

## Contributing

Ideas, bug reports and pull requests are welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md), or open an [issue](https://github.com/rabbybhuiyah/bumble-q/issues).

Good places to help: other camera models, Linux and macOS, more languages, faster Bangla recognition, and a settings file for his character.

## Author

Bumble Q was created by **Fazly Rabby Bhuiyan**: [rabbybhn.tech](https://rabbybhn.tech) · [GitHub](https://github.com/rabbybhuiyah)

## License

Copyright 2026-2027 Fazly Rabby Bhuiyan. Licensed under the [Apache License 2.0](LICENSE): you may use, change and share it,
also commercially, as long as you keep the license and the credits in [NOTICE](NOTICE).

Models and libraries that are downloaded separately keep their own licenses. The person detector is YOLOX-s (Apache-2.0);
its weights are not in this repository.
