"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { control, listen, talk, toCameraSound, type CameraState, type Night, type Tracking } from "@/lib/control";

const STEP_SECONDS = 0.3;
const MAX_TALK_MS = 29_000;
const TRACKING: { mode: Tracking; label: string }[] = [
  { mode: "off", label: "Off" }, { mode: "talking", label: "When we talk" }, { mode: "always", label: "Always" },
];
const NIGHT: Record<Night, string> = { auto: "Automatic", day: "Colour", night: "Infrared" };
const ARROWS = [
  { label: "Look up", sign: "▲", pan: 0, tilt: 0.5, area: "up" },
  { label: "Look left", sign: "◀", pan: -0.5, tilt: 0, area: "left" },
  { label: "Look right", sign: "▶", pan: 0.5, tilt: 0, area: "right" },
  { label: "Look down", sign: "▼", pan: 0, tilt: -0.5, area: "down" },
];

export function CameraControls({ cameraId, name, state, canControl, reload }: {
  cameraId: string; name: string; state: CameraState; canControl: boolean; reload: () => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const [talking, setTalking] = useState<"no" | "recording" | "sending">("no");
  const [hearing, setHearing] = useState(false);
  const moving = useRef(false);
  const recorder = useRef<MediaRecorder | null>(null);
  const wantsTalk = useRef(false);
  const ears = useRef<AbortController | null>(null);

  useEffect(() => () => {
    moving.current = false;
    wantsTalk.current = false;
    ears.current?.abort();
    if (recorder.current?.state === "recording") {
      recorder.current.onstop = null;
      recorder.current.stop();
      recorder.current.stream.getTracks().forEach((t) => t.stop());
    }
  }, []);

  const attempt = useCallback(async (what: () => Promise<unknown>) => {
    setError(null);
    try {
      await what();
      return true;
    } catch (e) {
      setError(e instanceof Error ? e.message : "That did not work.");
      return false;
    }
  }, []);
  const set = async (action: string, given: object) => { await attempt(() => control(cameraId, action, given)); reload(); };

  const steer = async (pan: number, tilt: number) => {
    if (moving.current) return;
    moving.current = true;
    do {
      if (!await attempt(() => control(cameraId, "move", { pan, tilt, seconds: STEP_SECONDS }))) moving.current = false;
    } while (moving.current);
  };
  const halt = () => { moving.current = false; };

  const startTalking = async () => {
    if (talking !== "no" || wantsTalk.current) return;
    wantsTalk.current = true;
    ears.current?.abort();
    const ok = await attempt(async () => {
      const mic = await navigator.mediaDevices.getUserMedia({ audio: true }).catch(() => {
        throw new Error("I need your microphone for this. Allow it in the browser and try again.");
      });
      if (!wantsTalk.current) { // let go while the browser was still asking
        mic.getTracks().forEach((t) => t.stop());
        return;
      }
      const parts: Blob[] = [];
      const r = new MediaRecorder(mic);
      recorder.current = r;
      const limit = setTimeout(() => { if (r.state === "recording") r.stop(); }, MAX_TALK_MS);
      r.ondataavailable = (e) => parts.push(e.data);
      r.onstop = async () => {
        clearTimeout(limit);
        mic.getTracks().forEach((t) => t.stop());
        wantsTalk.current = false;
        setTalking("sending");
        await attempt(async () => talk(cameraId, await toCameraSound(new Blob(parts, { type: r.mimeType }))));
        setTalking("no");
      };
      r.start();
      setTalking("recording");
    });
    if (!ok) wantsTalk.current = false;
  };
  const stopTalking = () => {
    wantsTalk.current = false;
    if (recorder.current?.state === "recording") recorder.current.stop();
  };

  const toggleListening = async () => {
    if (ears.current) return ears.current.abort();
    const stop = new AbortController();
    ears.current = stop;
    await attempt(() => listen(cameraId, stop.signal, () => setHearing(true)));
    ears.current = null;
    setHearing(false);
  };

  const { can } = state;
  const off = state.private || !canControl;

  return (
    <section className="card controls" aria-label={`Controls for ${name}`}>
      <div className="row between">
        <h2>{name}</h2>
        <button className={state.private ? "primary" : ""} disabled={!canControl} aria-pressed={state.private}
          onClick={() => set("privacy", { on: !state.private })}>
          {state.private ? "End privacy mode" : "Privacy mode"}
        </button>
      </div>
      {error && <p className="err" role="alert">{error}</p>}
      {!canControl && <p className="small muted">You can watch and listen. Only the owner can control the camera.</p>}
      {state.private && <p className="notice">Picture and sound are off, also for Bumble Q. They stay off until you end privacy mode.</p>}
      {!state.reachable && <p className="notice">The camera is not answering. Check that it has power and Wi-Fi.</p>}

      <div className="control-groups">
        <div>
          <h3>Look around</h3>
          {can.move ? (
            <div className="pad">
              {ARROWS.map((a) => (
                <HoldButton key={a.area} style={{ gridArea: a.area }} aria-label={a.label} disabled={off}
                  onHold={() => void steer(a.pan, a.tilt)} onLetGo={halt}>{a.sign}</HoldButton>
              ))}
            </div>
          ) : <p className="small muted">Not available.</p>}
        </div>

        <div>
          <h3>Follow people</h3>
          <div className="seg" role="group" aria-label="Follow people">
            {TRACKING.map((t) => (
              <button key={t.mode} disabled={!canControl} aria-pressed={state.tracking === t.mode}
                onClick={() => set("tracking", { mode: t.mode })}>{t.label}</button>
            ))}
          </div>
          <p className="small muted">Bumble Q does the following, so it must be awake. It waits 30 seconds after you steer.</p>
        </div>

        <div>
          <h3>Talk and listen</h3>
          <div className="row">
            <HoldButton className={talking === "recording" ? "primary" : ""} disabled={off || !can.talk || talking === "sending"}
              onHold={() => void startTalking()} onLetGo={stopTalking}>
              {talking === "recording" ? "Let go to send" : talking === "sending" ? "Playing..." : "Hold to talk"}
            </HoldButton>
            <button disabled={state.private || !can.listen || talking !== "no"} aria-pressed={hearing} onClick={toggleListening}>
              {hearing ? "Stop listening" : "Listen"}
            </button>
          </div>
        </div>

        <div>
          <h3>Scare someone off</h3>
          <div className="row">
            <button className={state.siren ? "primary" : ""} disabled={off || !can.talk} aria-pressed={state.siren}
              onClick={() => set("siren", { on: !state.siren })}>
              {state.siren ? "Stop the siren" : "Sound the siren"}
            </button>
            {can.light && <>
              <button disabled={off} onClick={() => set("light", { on: true })}>Light on</button>
              <button disabled={off} onClick={() => set("light", { on: false })}>Light off</button>
            </>}
          </div>
          {state.reachable && !can.light && <p className="small muted">This camera does not let the panel use a spotlight.</p>}
        </div>

        <div>
          <h3>Night vision</h3>
          {can.night.length > 0 ? (
            <div className="seg" role="group" aria-label="Night vision">
              {can.night.map((m) => (
                <button key={m} disabled={off} aria-pressed={state.night === m} onClick={() => set("night", { mode: m })}>{NIGHT[m]}</button>
              ))}
            </div>
          ) : <p className="small muted">{state.reachable ? "This camera does not let the panel change it. Use the Imou Life app." : "Not available."}</p>}
        </div>
      </div>
    </section>
  );
}

/** A button that acts while it is held, with a finger, a mouse or the keyboard. */
function HoldButton({ onHold, onLetGo, ...rest }: React.ComponentProps<"button"> & { onHold: () => void; onLetGo: () => void }) {
  return (
    <button
      {...rest}
      onPointerDown={(e) => {
        if (e.button) return;
        e.currentTarget.setPointerCapture(e.pointerId);
        onHold();
      }}
      onPointerUp={onLetGo}
      onPointerCancel={onLetGo}
      onKeyDown={(e) => {
        if ((e.key !== " " && e.key !== "Enter") || e.repeat) return;
        e.preventDefault();
        onHold();
      }}
      onKeyUp={onLetGo}
      onBlur={onLetGo}
    />
  );
}
