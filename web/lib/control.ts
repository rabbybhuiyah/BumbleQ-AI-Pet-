// Camera controls go straight to the edge agent on this computer, which checks the visitor's sign-in.
import { ApiError, LIVE_URL } from "./api";

export type Tracking = "off" | "talking" | "always";
export type Night = "auto" | "day" | "night";
export type CameraState = {
  reachable: boolean; private: boolean; tracking: Tracking; people: number; siren: boolean; night: Night | null;
  can: { move: boolean; talk: boolean; listen: boolean; light: boolean; night: Night[] };
};

export const TALK_RATE = 8000;
const LISTEN_RATE = 16000;

async function call(cameraId: string, action: string, init?: RequestInit): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(`${LIVE_URL}/control/${cameraId}/${action}`, { ...init, credentials: "include" });
  } catch (e) {
    if (init?.signal?.aborted) throw e;
    throw new ApiError(0, "I can't reach the camera agent. Start Bumble Q on this computer first.");
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new ApiError(res.status, body?.detail ?? "That did not work. Please try again.");
  }
  return res;
}

export const cameraState = async (id: string): Promise<CameraState> => (await call(id, "state")).json();
export const control = (id: string, action: string, given: object) => call(id, action, { method: "POST", body: JSON.stringify(given) });
export const talk = (id: string, pcm: Int16Array<ArrayBuffer>) => call(id, "talk", { method: "POST", body: pcm });

/** A recording from this computer's microphone as the 8 kHz sound the camera plays. */
export async function toCameraSound(recording: Blob): Promise<Int16Array<ArrayBuffer>> {
  const sound = await new OfflineAudioContext(1, 1, TALK_RATE).decodeAudioData(await recording.arrayBuffer());
  return Int16Array.from(sound.getChannelData(0), (v) => Math.max(-1, Math.min(1, v)) * 32767);
}

/** Plays the camera's microphone here until the signal aborts. Resolves when the sound ends. */
export async function listen(id: string, signal: AbortSignal, onStart: () => void): Promise<void> {
  const audio = new AudioContext();
  try {
    const reader = (await call(id, "listen", { signal })).body!.getReader();
    onStart();
    let at = 0;
    let odd: number[] = []; // a sample can be split between two chunks
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return;
      const bytes = new Uint8Array(odd.length + value.length);
      bytes.set(odd);
      bytes.set(value, odd.length);
      const count = bytes.length >> 1;
      odd = bytes.length % 2 ? [bytes[bytes.length - 1]] : [];
      if (!count) continue;
      const view = new DataView(bytes.buffer);
      const buffer = audio.createBuffer(1, count, LISTEN_RATE);
      const out = buffer.getChannelData(0);
      for (let i = 0; i < count; i++) out[i] = view.getInt16(i * 2, true) / 32768;
      const node = audio.createBufferSource();
      node.buffer = buffer;
      node.connect(audio.destination);
      // Stay just behind the live sound: catch up after a gap, drop what would add delay.
      if (at < audio.currentTime) at = audio.currentTime + 0.15;
      if (at > audio.currentTime + 1) continue;
      node.start(at);
      at += buffer.duration;
    }
  } catch (e) {
    if (!signal.aborted) throw e;
  } finally {
    await audio.close();
  }
}
