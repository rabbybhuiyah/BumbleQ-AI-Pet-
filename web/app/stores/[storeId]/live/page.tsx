"use client";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { CameraControls } from "@/components/CameraControls";
import { LiveImage } from "@/components/LiveImage";
import { Shell } from "@/components/Shell";
import { liveUrl, type Camera, type Me } from "@/lib/api";
import { cameraState, type CameraState } from "@/lib/control";
import { useApi } from "@/lib/useApi";

const LAYOUTS = [1, 4, 9];
const STATE_MS = 3000;
const GRID_MS = 100; // several pictures at once: ten a second each is plenty
const NOBODY_MS = 60_000; // someone who returns within a minute is not a new arrival

type Status = { state: CameraState | null; error: string | null };

export default function LivePage() {
  const { storeId } = useParams<{ storeId: string }>();
  const me = useApi<Me>("/auth/me");
  const cameras = useApi<Camera[]>(`/stores/${storeId}/cameras`);
  const [size, setSize] = useState(4);
  const [first, setFirst] = useState(0);
  const [picked, setPicked] = useState<string | null>(null);
  const [alerts, setAlerts] = useState(false);
  const [alertError, setAlertError] = useState<string | null>(null);

  const all = cameras.data ?? [];
  const current = all.find((c) => c.id === picked) ?? all[0];
  const shown = size === 1 ? (current ? [current] : []) : all.slice(first, first + size);

  const toggleAlerts = async () => {
    setAlertError(null);
    if (alerts) return setAlerts(false);
    if (!("Notification" in window) || await Notification.requestPermission() !== "granted") {
      return setAlertError("Your browser is blocking notifications. Allow them for this page and try again.");
    }
    setAlerts(true);
  };

  return (
    <Shell>
      <div className="head">
        <div>
          <h1>Live view</h1>
          <p className="small muted">Pick a camera to control it. Video stays on this computer.</p>
        </div>
        <div className="row">
          <button aria-pressed={alerts} onClick={toggleAlerts}>{alerts ? "Arrival alerts are on" : "Tell me when someone arrives"}</button>
          <div className="seg" role="group" aria-label="Cameras on screen">
            {LAYOUTS.map((n) => <button key={n} aria-pressed={n === size} onClick={() => { setSize(n); setFirst(0); }}>{n}</button>)}
          </div>
        </div>
      </div>
      {alertError && <p className="err" role="alert">{alertError}</p>}
      {alerts && <p className="small muted">Keep this page open. Alerts stop when you close it.</p>}
      {cameras.error && <p className="err">{cameras.error}</p>}
      {cameras.data?.length === 0 && <div className="card empty">No cameras yet. Add one in Home settings.</div>}
      <div className={`wall wall-${size}`}>
        {shown.map((c) => (
          <Tile key={`${c.id}-${size === 1}`} camera={c} big={size === 1} selected={c.id === current?.id}
            alone={shown.length === 1} onPick={() => setPicked(c.id)} />
        ))}
      </div>
      {size > 1 && all.length > size && (
        <div className="row pages">
          <button disabled={first === 0} onClick={() => setFirst(first - size)}>Previous</button>
          <span className="small muted">{first + 1} to {Math.min(first + size, all.length)} of {all.length}</span>
          <button disabled={first + size >= all.length} onClick={() => setFirst(first + size)}>Next</button>
        </div>
      )}
      {current && <Controls key={current.id} camera={current} canControl={!!me.data && me.data.role !== "viewer"} />}
      {alerts && all.map((c) => <Doorbell key={c.id} camera={c} />)}
    </Shell>
  );
}

function Tile({ camera, big, selected, alone, onPick }: {
  camera: Camera; big: boolean; selected: boolean; alone: boolean; onPick: () => void;
}) {
  const [live, setLive] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [at, setAt] = useState({ x: 50, y: 50 });
  const follow = (e: React.PointerEvent) => {
    const box = e.currentTarget.getBoundingClientRect();
    setAt({ x: ((e.clientX - box.left) / box.width) * 100, y: ((e.clientY - box.top) / box.height) * 100 });
  };
  return (
    <div className={`tile-live${selected && !big ? " picked" : ""}`}>
      <button className="screen" aria-pressed={selected} aria-label={`Control ${camera.name}`} onClick={onPick}
        onPointerMove={zoom > 1 ? follow : undefined}>
        <span className="zoomed" style={{ transform: `scale(${zoom})`, transformOrigin: `${at.x}% ${at.y}%` }}>
          <LiveImage url={liveUrl(camera.id)} alt={`Live picture from ${camera.name}`} onStatus={setLive} everyMs={alone ? 0 : GRID_MS} />
        </span>
        {!live && <span className="nothing">No picture right now</span>}
      </button>
      <div className="row between caption">
        <span><span className={`dot${live ? " on" : ""}`} /> {camera.name}</span>
        {big && (
          <label className="row small">Zoom
            <input type="range" min={1} max={4} step={0.5} value={zoom} onChange={(e) => setZoom(Number(e.target.value))} />
            {zoom}×
          </label>
        )}
      </div>
    </div>
  );
}

function useCameraState(cameraId: string): Status & { reload: () => void } {
  const [status, setStatus] = useState<Status>({ state: null, error: null });
  const alive = useRef(true);
  const reload = useCallback(async () => {
    try {
      const state = await cameraState(cameraId);
      if (alive.current) setStatus({ state, error: null });
    } catch (e) {
      if (alive.current) setStatus({ state: null, error: e instanceof Error ? e.message : "No answer." });
    }
  }, [cameraId]);
  useEffect(() => {
    alive.current = true;
    let timer: ReturnType<typeof setTimeout>;
    const loop = async () => {
      await reload();
      if (alive.current) timer = setTimeout(loop, STATE_MS);
    };
    void loop();
    return () => { alive.current = false; clearTimeout(timer); };
  }, [reload]);
  return { ...status, reload };
}

function Controls({ camera, canControl }: { camera: Camera; canControl: boolean }) {
  const { state, error, reload } = useCameraState(camera.id);
  if (error) return <p className="notice" role="status">{error}</p>;
  return state && <CameraControls cameraId={camera.id} name={camera.name} state={state} canControl={canControl} reload={reload} />;
}

/** Rings, as a browser notification, when a camera sees someone after a minute with nobody. */
function Doorbell({ camera }: { camera: Camera }) {
  const { state } = useCameraState(camera.id);
  const seenAt = useRef<number | null>(null);
  useEffect(() => {
    if (!state) return;
    const now = Date.now();
    if (seenAt.current === null) seenAt.current = state.people ? now : 0; // whoever is there already does not ring
    if (!state.people) return;
    if (now - seenAt.current > NOBODY_MS) new Notification("Someone is here", { body: `${camera.name} sees someone.`, tag: camera.id });
    seenAt.current = now;
  }, [state, camera]);
  return null;
}
