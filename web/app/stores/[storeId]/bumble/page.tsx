"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import Puppy from "@/components/Puppy";
import { LiveImage } from "@/components/LiveImage";
import { Shell } from "@/components/Shell";
import { ApiError, liveUrl, type Me } from "@/lib/api";
import { petState, tell, type Doing, type Habits, type Mood, type Pet } from "@/lib/pet";
import { useApi } from "@/lib/useApi";

const EVERY_MS = 1000;
const FEELS: Record<Mood, string> = {
  happy: "I feel happy", curious: "I feel curious", alert: "Ooh, what was that?", sleepy: "I feel sleepy", hurt: "You hurt my feelings", annoyed: "Hmph! I am not a doorbell",
};
const DOES: Record<Doing, string> = {
  listening: "Listening to you", thinking: "Thinking", speaking: "Talking", watching: "Looking around", resting: "Napping",
};
const STEPS: { on: Doing[]; name: string; how: string }[] = [
  { on: ["watching"], name: "Sees", how: "An object detector finds people and things in the camera picture. Faces are matched on this computer." },
  { on: ["listening"], name: "Hears", how: "Whisper turns English and Bangla speech into words on this computer, and tells voices apart." },
  { on: ["thinking"], name: "Thinks", how: "DeepSeek gets the words, my mood and my memories, and writes an answer in my character." },
  { on: ["speaking"], name: "Speaks", how: "A neural child voice reads each sentence as it is written, so I start talking early." },
];
const TRICKS = [
  { label: "Tell a joke", ask: "Tell me a short, funny joke." },
  { label: "Ask a riddle", ask: "Ask me a funny riddle." },
  { label: "Share a fact", ask: "Tell me one surprising true fact." },
  { label: "Tell a story", ask: "Tell me a very short bedtime story about a tiny robot." },
];
const PAD = [
  { move: "up", label: "Look up", sign: "▲" }, { move: "left", label: "Look left", sign: "◀" }, { move: "me", label: "Look at me", sign: "●" },
  { move: "right", label: "Look right", sign: "▶" }, { move: "down", label: "Look down", sign: "▼" },
];
const SWITCHES: { key: "chatty" | "idle_motion" | "sounds"; label: string; hint: string }[] = [
  { key: "chatty", label: "Start conversations", hint: "I say something when I see you and it is quiet." },
  { key: "idle_motion", label: "Fidget", hint: "I move my head a little when nobody talks." },
  { key: "sounds", label: "Chirps and crying", hint: "Little sounds besides my voice." },
];
const SLIDERS: { key: "chat_every" | "sleepy_after" | "happy_for"; label: string; max: number; step: number }[] = [
  { key: "chat_every", label: "Quiet time before I start talking", max: 600, step: 10 },
  { key: "sleepy_after", label: "Boredom before I get sleepy", max: 1800, step: 30 },
  { key: "happy_for", label: "How long a chat keeps me happy", max: 600, step: 10 },
];

function ago(seconds: number): string {
  if (seconds < 60) return `${seconds} s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min`;
  return `${Math.floor(seconds / 3600)} h ${Math.floor((seconds % 3600) / 60)} min`;
}

const length = (s: number) => [s >= 60 && `${Math.floor(s / 60)} min`, s % 60 > 0 && `${s % 60} s`].filter(Boolean).join(" ");

export default function BumblePage() {
  const me = useApi<Me>("/auth/me");
  const [pet, setPet] = useState<Pet | null>(null);
  const [problem, setProblem] = useState<ApiError | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [guest, setGuest] = useState(false);
  const alive = useRef(true);

  const load = useCallback(async () => {
    try {
      const now = await petState();
      if (alive.current) { setPet(now); setProblem(null); }
    } catch (e) {
      if (alive.current) { setPet(null); setProblem(e instanceof ApiError ? e : new ApiError(0, "Bumble Q is asleep.")); }
    }
  }, []);
  useEffect(() => {
    alive.current = true;
    let timer: ReturnType<typeof setTimeout>;
    const loop = async () => { await load(); if (alive.current) timer = setTimeout(loop, EVERY_MS); };
    void loop();
    return () => { alive.current = false; clearTimeout(timer); };
  }, [load]);

  const act = async (what: string, given?: object) => {
    setError(null);
    try { await tell(what, given); await load(); return true; }
    catch (e) { setError(e instanceof Error ? e.message : "That did not work."); return false; }
  };
  const owner = !!me.data && me.data.role !== "viewer";
  const asleep = !pet;

  return (
    <Shell>
      <div className="head">
        <h1>Bumble Q</h1>
        <button aria-pressed={guest} onClick={() => setGuest(!guest)}>{guest ? "Guest view is on" : "Guest view"}</button>
      </div>
      {guest && <p className="notice guest-note">Showing him to someone? His camera, conversations, memories and faces are hidden.</p>}

      <section className={`stagecard is-${asleep ? "asleep" : pet.mood}`} aria-label="Bumble Q now">
        <button className="poke" disabled={asleep || !owner} onClick={() => act("tickle")} aria-label="Tap Bumble Q on the head">
          <Puppy mood={pet?.mood ?? "sleepy"} doing={pet?.doing} asleep={asleep} />
        </button>
        <div className="stagetext">
          {asleep ? (
            problem && problem.status !== 0 ? <><h2>I can’t show you that</h2><p>{problem.message}</p></> :
            problem ? <><h2>Shh, I’m asleep</h2><p>Double-click “Bumble Q” on your computer to wake me. This page wakes up with me.</p></> :
            <h2>Looking for Bumble Q</h2>
          ) : <>
            <p className="now"><span className={`dot${pet.doing === "resting" ? "" : " on"}`} />{pet.private ? "Privacy mode" : DOES[pet.doing]}</p>
            <h2>{pet.saying && !guest ? `“${pet.saying}”` : pet.doing === "resting" ? "Zzz. Say my name to wake me" : FEELS[pet.mood]}</h2>
            <p className="facts">Awake for {ago(pet.awake_seconds)}. Times I spoke: {pet.replies}. Cried: {pet.cries}. Head taps: {pet.taps}.</p>
            {!pet.eyes && !pet.private && <p className="facts">I can’t see right now. Check my camera.</p>}
          </>}
          {!asleep && <p className="small poke-hint">Tap my head. I dare you.</p>}
        </div>
      </section>
      <p className="err live-err" role="alert">{error}</p>

      {pet && <>
        <div className="bumble-grid">
          <Chat pet={pet} guest={guest} owner={owner} act={act} />
          <div className="stack">
            <section className="card" aria-label="Feelings and tricks">
              <h2>Play with me</h2>
              <div className="row chips">
                {TRICKS.map((t) => <button key={t.label} disabled={!owner} onClick={() => act("ask", { text: t.ask })}>{t.label}</button>)}
              </div>
              <h2>My feelings</h2>
              <div className="row chips">
                <button disabled={!owner} onClick={() => act("scold")}>Scold me</button>
                <button disabled={!owner} onClick={() => act("sorry")}>Say sorry</button>
                {pet.resting ? <button className="primary" disabled={!owner} onClick={() => act("wake")}>Wake me up</button>
                  : <button disabled={!owner} onClick={() => act("sleep")}>Nap time</button>}
              </div>
            </section>
            <section className="card" aria-label="Move his head">
              <h2>Move my head</h2>
              <div className="headmoves">
                <div className="pad">
                  {PAD.map((p) => <button key={p.move} style={{ gridArea: p.move === "me" ? "2 / 2" : p.move }} aria-label={p.label} title={p.label}
                    disabled={!owner || pet.private} onClick={() => act("move", { text: p.move })}>{p.sign}</button>)}
                </div>
                <div className="stack tight">
                  {[["nod", "Nod"], ["shake", "Shake"], ["around", "Look around"]].map(([move, label]) =>
                    <button key={move} disabled={!owner || pet.private} onClick={() => act("move", { text: move })}>{label}</button>)}
                </div>
              </div>
            </section>
          </div>
        </div>

        <How doing={pet.doing} />

        <div className="bumble-grid">
          <Eyes pet={pet} guest={guest} />
          <Day pet={pet} />
        </div>
        <div className="bumble-grid">
          <Memories pet={pet} guest={guest} owner={owner} act={act} />
          <HabitsCard habits={pet.settings} limits={pet.limits} owner={owner} act={act} />
        </div>
      </>}
    </Shell>
  );
}

type Act = (what: string, given?: object) => Promise<boolean>;

function Chat({ pet, guest, owner, act }: { pet: Pet; guest: boolean; owner: boolean; act: Act }) {
  const [text, setText] = useState("");
  const [mode, setMode] = useState<"ask" | "say">("ask");
  const [sending, setSending] = useState(false);
  const log = useRef<HTMLOListElement>(null);
  const last = pet.talk.at(-1);
  const newest = `${last?.who}${last?.text}`;
  useEffect(() => { if (log.current) log.current.scrollTop = log.current.scrollHeight; }, [newest]);
  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    setSending(true);
    if (await act(mode, { text })) setText("");
    setSending(false);
  };
  return (
    <section className="card chat" aria-label="Talk to Bumble Q">
      <h2>Talk to me</h2>
      {guest ? <p className="empty">Our conversation is private.</p> : (
        <ol ref={log} className="talk" tabIndex={0} aria-label="What we said">
          {pet.talk.length === 0 && <li className="empty">Say “Bumble Q” near me, or write below.</li>}
          {pet.talk.map((line, i) => (
            <li key={i} className={line.who === "Bumble Q" ? "his" : "yours"}>
              <span className="who">{line.who}, {line.at < 5 ? "just now" : `${ago(line.at)} ago`}</span>{line.text}
            </li>
          ))}
          {pet.doing === "thinking" && <li className="his thinking"><i /><i /><i /><span className="sr">Thinking</span></li>}
        </ol>
      )}
      <form onSubmit={send}>
        <div className="seg" role="group" aria-label="What to do with your words">
          <button type="button" aria-pressed={mode === "ask"} onClick={() => setMode("ask")}>Ask me</button>
          <button type="button" aria-pressed={mode === "say"} onClick={() => setMode("say")}>Make me say it</button>
        </div>
        <div className="row send">
          <input aria-label={mode === "ask" ? "Your question" : "Words for Bumble Q to say"} value={text} maxLength={300} required disabled={!owner}
            placeholder={mode === "ask" ? "Why is the sky blue?" : "Dinner is ready!"} onChange={(e) => setText(e.target.value)} />
          <button className="primary" disabled={!owner || sending || !text.trim()}>{mode === "ask" ? "Ask" : "Say it"}</button>
        </div>
      </form>
      {!owner && <p className="small muted">You can watch. Only his owner can tell him what to do.</p>}
    </section>
  );
}

function How({ doing }: { doing: Doing }) {
  return (
    <section className="card how" aria-label="How Bumble Q works">
      <h2>How I work</h2>
      <ol>
        {STEPS.map((s) => (
          <li key={s.name} className={s.on.includes(doing) ? "on" : ""} aria-current={s.on.includes(doing) ? "step" : undefined}>
            <b>{s.name}</b><span>{s.how}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}

function Eyes({ pet, guest }: { pet: Pet; guest: boolean }) {
  const [live, setLive] = useState(false);
  const things = [...new Set(pet.sees)].map((name) => ({ name, n: pet.sees.filter((s) => s === name).length }));
  const hidden = guest || pet.private;
  return (
    <section className="card" aria-label="What he sees">
      <h2>What I see</h2>
      <div className="eyeview">
        {!hidden && <LiveImage url={liveUrl(pet.camera)} alt="Live picture from Bumble Q's eye" onStatus={setLive} everyMs={100} />}
        {(hidden || !live) && <span>{pet.private ? "Privacy mode is on" : guest ? "Hidden in guest view" : "No picture right now"}</span>}
      </div>
      <div className="row chips">
        {things.map((t) => <span key={t.name} className="chip">{t.name}{t.n > 1 && ` × ${t.n}`}</span>)}
        {things.length === 0 && <span className="small muted">Nothing I recognise.</span>}
        {!guest && pet.here.map((name) => <span key={name} className="chip friend">{name} is here</span>)}
      </div>
    </section>
  );
}

function Day({ pet }: { pet: Pet }) {
  const oldest = Math.max(pet.moods[0]?.ago ?? 0, 1);
  const parts = pet.moods.map((m, i) => ({ mood: m.mood, long: m.ago - (pet.moods[i + 1]?.ago ?? 0) }));
  const total = (mood: Mood) => parts.filter((p) => p.mood === mood).reduce((sum, p) => sum + p.long, 0);
  const felt = (["happy", "curious", "alert", "sleepy", "hurt", "annoyed"] as Mood[]).filter((m) => total(m) > 0);
  return (
    <section className="card" aria-label="His moods since he woke up">
      <h2>My moods since I woke up</h2>
      <div className="moodbar" aria-hidden="true">
        {parts.map((p, i) => <i key={i} className={`mood-${p.mood}`} style={{ flexGrow: p.long / oldest }} title={`${p.mood}, ${ago(p.long)}`} />)}
      </div>
      <ul className="moodlist">
        {felt.map((m) => <li key={m}><i className={`mood-${m}`} />{m[0].toUpperCase() + m.slice(1)}<span className="num muted">{ago(total(m))}</span></li>)}
      </ul>
    </section>
  );
}

function Memories({ pet, guest, owner, act }: { pet: Pet; guest: boolean; owner: boolean; act: Act }) {
  const [find, setFind] = useState("");
  const [fact, setFact] = useState("");
  const [sure, setSure] = useState<string | null>(null);
  if (guest) return (
    <section className="card" aria-label="His memory"><h2>What I remember</h2>
      <p className="big num">{pet.memories.length}</p><p className="muted">things people taught me, and {pet.faces.length} {pet.faces.length === 1 ? "face" : "faces"}. They are private.</p>
    </section>
  );
  const shown = pet.memories.filter((m) => m.fact.toLowerCase().includes(find.toLowerCase())).reverse();
  const teach = async (e: React.FormEvent) => { e.preventDefault(); if (await act("teach", { text: fact })) setFact(""); };
  const forget = (what: string, key: string, text: string) => sure === key
    ? <button className="danger" onClick={() => { setSure(null); void act(what, { text }); }}>Really forget?</button>
    : <button disabled={!owner} aria-label={`Forget: ${text}`} onClick={() => setSure(key)}>Forget</button>;
  return (
    <section className="card" aria-label="His memory">
      <h2>What I remember</h2>
      <form className="row send" onSubmit={teach}>
        <input aria-label="Something to teach him" placeholder="Teach me something" value={fact} maxLength={300} required disabled={!owner} onChange={(e) => setFact(e.target.value)} />
        <button className="primary" disabled={!owner || !fact.trim()}>Teach me</button>
      </form>
      {pet.memories.length > 5 && <input type="search" aria-label="Search his memories" placeholder={`Search ${pet.memories.length} memories`} value={find} onChange={(e) => setFind(e.target.value)} />}
      <ul className="memories" tabIndex={0} aria-label="Memories">
        {shown.map((m, i) => <li key={m.fact}><span>{m.fact}{m.since && <small>{m.since}</small>}</span>{forget("forget", `m${i}${m.fact}`, m.fact)}</li>)}
        {shown.length === 0 && <li className="muted">{find ? "I don’t remember anything like that." : "Nothing yet. Teach me!"}</li>}
      </ul>
      <h2>Faces I know</h2>
      <ul className="memories">
        {pet.faces.map((f) => <li key={f.name}><span>{f.name}{f.bangla !== f.name && ` (${f.bangla})`}</span>{forget("forget-face", `f${f.name}`, f.name)}</li>)}
        {pet.faces.length === 0 && <li className="muted">Nobody yet. Stand in front of me and say “remember my face”.</li>}
      </ul>
    </section>
  );
}

function HabitsCard({ habits, limits, owner, act }: { habits: Habits; limits: Pet["limits"]; owner: boolean; act: Act }) {
  const [draft, setDraft] = useState<Partial<Habits>>({});
  const save = async (key: keyof Habits, value: number | boolean) => {
    setDraft((d) => ({ ...d, [key]: value }));
    await act("settings", { [key]: value });
    // He reads his habits about once a second; keep showing the choice until he has.
    setTimeout(() => setDraft((d) => { const rest = { ...d }; delete rest[key]; return rest; }), 2500);
  };
  const now = { ...habits, ...draft };
  return (
    <section className="card" aria-label="His habits">
      <h2>My habits</h2>
      {SWITCHES.map((s) => (
        <label key={s.key} className="switch">
          <span><b>{s.label}</b>{s.hint}</span>
          <input type="checkbox" role="switch" checked={now[s.key]} disabled={!owner} onChange={(e) => void save(s.key, e.target.checked)} />
        </label>
      ))}
      {SLIDERS.map((s) => (
        <label key={s.key} className="slider">
          <span>{s.label}<b className="num">{length(Math.round(now[s.key]))}</b></span>
          <input type="range" min={Math.max(limits[s.key]?.[0] ?? s.step, s.step)} max={Math.max(s.max, habits[s.key])} step={s.step} value={now[s.key]} disabled={!owner}
            onChange={(e) => setDraft((d) => ({ ...d, [s.key]: Number(e.target.value) }))}
            onPointerUp={(e) => void save(s.key, Number(e.currentTarget.value))} onKeyUp={(e) => void save(s.key, Number(e.currentTarget.value))} />
        </label>
      ))}
    </section>
  );
}
