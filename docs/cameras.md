[Back to the README](../README.md)

# Cameras

## Imou camera (local RTSP)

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

## Live view

The camera page shows live video with a named box around each person and everyday object (80 kinds). It comes
straight from the agent (`--live-port`, default 8090, `0` turns it off) and only
works in a browser on the computer running the agent; it is not uploaded, and
people are not blurred in it. A local webcam can only be opened once, so
`webcam://` sources may have no live view while they are being analysed.

## Camera controls

*Live view* in the dashboard shows 1, 4 or 9 cameras at once. Pick one to
steer it, follow people, talk and listen, sound a siren (played through the camera's speaker), choose night
vision or switch on privacy mode; it offers only what the camera says it can do. Privacy mode closes picture and
sound for the dashboard, the counting and the pet, turns the lens down, and stays on after a restart. The controls
run in the edge agent and answer only a dashboard page on the same computer, for someone signed in who may
control that camera. The pet and the dashboard take turns at the speaker, because two connections jam it.
