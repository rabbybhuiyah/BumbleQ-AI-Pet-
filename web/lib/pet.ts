// Bumble Q's own page talks straight to him on this computer; he checks the visitor's sign-in.
import { ApiError } from "./api";

export const PET_URL = process.env.NEXT_PUBLIC_PET_URL ?? "http://localhost:8091";
export type Mood = "happy" | "curious" | "alert" | "sleepy" | "hurt" | "annoyed";
export type Doing = "listening" | "thinking" | "speaking" | "watching" | "resting";
/** How far his mouth is open and how wide it is, 0 to 1. */
export type Shape = { open: number; wide: number };
export type Habits = {
  idle_motion: boolean; chatty: boolean; sounds: boolean;
  fidget_every?: number; chat_every: number; sleepy_after: number; happy_for: number; tap_shift: number;
};
export type Person = {
  name: string; bn: string; first: string; last: string; face: boolean; voice: boolean; owner?: boolean; facts: string[];
};
export type Memory = {
  fact: string; since?: string; private?: boolean; id?: string; tier?: "session" | "long_term"; pinned?: boolean; verified?: boolean;
  confidence_score?: number; expires_at?: string; review_reason?: string; conflicts_with?: string[];
};
export type Review = { conflicts: [Memory, Memory][]; quarantined: Memory[]; replaced: (Memory & { status: "superseded" | "merged"; by: string })[] };
export type Pet = {
  mood: Mood; resting: boolean; doing: Doing; saying: string; private: boolean; eyes: boolean; camera: string;
  sees: string[]; people: number; here: string[]; awake_seconds: number; replies: number; cries: number; taps: number;
  talk: { who: string; text: string; at: number }[]; moods: { mood: Mood; ago: number }[];
  memories: Memory[]; faces: { name: string; bangla: string }[];
  settings: Habits; limits: Record<string, [number, number]>;
  // These are missing while an older Bumble Q is still running.
  known?: Person[]; summaries?: { day: string; who: string[]; text: string }[]; lines?: string[]; review?: Review;
};

/** The camera plays his voice a little after it is sent, so the lips wait this many milliseconds. */
export const LAG = 250;

/** Follows him live: each mouth shape, and what he does and feels, the moment it changes. Returns how to stop. */
export function follow(onShape: (shape: Shape) => void, onChange: (now: { doing: Doing; mood: Mood } | null) => void): () => void {
  let source: EventSource | null = null, again: ReturnType<typeof setTimeout>, last = "", stopped = false;
  const open = () => {
    source = new EventSource(`${PET_URL}/face`, { withCredentials: true });
    source.onmessage = (e) => {
      const [opened, wide, doing, mood] = String(e.data).split(" ");
      onShape({ open: Number(opened) / 100, wide: Number(wide) / 100 });
      if (last !== `${doing} ${mood}`) { last = `${doing} ${mood}`; onChange({ doing: doing as Doing, mood: mood as Mood }); }
    };
    source.onerror = () => { // asleep, or an older Bumble Q without this
      source?.close();
      if (last) { last = ""; onChange(null); }
      if (!stopped) again = setTimeout(open, 4000);
    };
  };
  open();
  return () => { stopped = true; clearTimeout(again); source?.close(); };
}

async function call(path: string, init?: RequestInit): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(`${PET_URL}${path}`, { ...init, credentials: "include" });
  } catch {
    throw new ApiError(0, "Bumble Q is asleep.");
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new ApiError(res.status, body?.detail ?? "That did not work. Please try again.");
  }
  return res;
}

export const petState = async (): Promise<Pet> => (await call("/panel.json")).json();
export const tell = (what: string, given: object = {}) => call(`/do/${what}`, { method: "POST", body: JSON.stringify(given) });
