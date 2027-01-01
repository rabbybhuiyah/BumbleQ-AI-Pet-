// Bumble Q's own page talks straight to him on this computer; he checks the visitor's sign-in.
import { ApiError } from "./api";

export const PET_URL = process.env.NEXT_PUBLIC_PET_URL ?? "http://localhost:8091";
export type Mood = "happy" | "curious" | "alert" | "sleepy" | "hurt" | "annoyed";
export type Doing = "listening" | "thinking" | "speaking" | "watching" | "resting";
export type Habits = {
  idle_motion: boolean; chatty: boolean; sounds: boolean;
  fidget_every?: number; chat_every: number; sleepy_after: number; happy_for: number; tap_shift: number;
};
export type Person = {
  name: string; bn: string; first: string; last: string; face: boolean; voice: boolean; owner?: boolean; facts: string[];
};
export type Pet = {
  mood: Mood; resting: boolean; doing: Doing; saying: string; private: boolean; eyes: boolean; camera: string;
  sees: string[]; people: number; here: string[]; awake_seconds: number; replies: number; cries: number; taps: number;
  talk: { who: string; text: string; at: number }[]; moods: { mood: Mood; ago: number }[];
  memories: { fact: string; since?: string; private?: boolean }[]; faces: { name: string; bangla: string }[];
  settings: Habits; limits: Record<string, [number, number]>;
  // These are missing while an older Bumble Q is still running.
  known?: Person[]; summaries?: { day: string; who: string[]; text: string }[]; lines?: string[];
};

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
