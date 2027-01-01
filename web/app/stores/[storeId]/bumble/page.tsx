"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import Face from "@/components/Face";
import { LiveImage } from "@/components/LiveImage";
import { Shell } from "@/components/Shell";
import { ApiError, liveUrl, type Me } from "@/lib/api";
import { follow, LAG, petState, tell, type Shape, type Doing, type Habits, type Memory, type Mood, type Pet, type Review } from "@/lib/pet";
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
  { on: ["thinking"], name: "Thinks", how: "DeepSeek gets the words, my mood and the memories that fit, and writes an answer in my character." },
  { on: ["speaking"], name: "Speaks", how: "A neural child voice reads each sentence as it is written, so I start talking early." },
];
const TRICKS = [
  { label: "Tell a joke", ask: "Tell me a short, funny joke." },
  { label: "Ask a riddle", ask: "Ask me a funny riddle." },
  { label: "Share a fact", ask: "Tell me one surprising true fact." },
  { label: "Tell a story", ask: "Tell me a very short bedtime story about a tiny robot." },
];
const MORE = [
  { label: "Sing a song", ask: "Sing me a very short, silly song that you made up." },
  { label: "Quiz me", ask: "Ask me one easy quiz question and wait for my answer." },
];
type Step = [what: string, given?: object];
const ROUTINES: { label: string; steps: Step[]; moves?: boolean }[] = [
  { label: "Good morning", steps: [["wake"], ["ask", { text: "Say a cheerful good morning to everyone at home, with today's day, in two short sentences." }]] },
  { label: "Hello to guests", steps: [["move", { text: "me" }], ["ask", { text: "We have guests. Say hello and introduce yourself to them in two short sentences." }]], moves: true },
  { label: "Little dance", steps: [["dance"]], moves: true },
  { label: "Good night", steps: [["say", { text: "Good night, everyone! Sweet dreams. I will dream of batteries." }], ["sleep"]] },
];
const TABS = [["talk", "Talk and play"], ["senses", "Eyes and moods"], ["memory", "Memory and people"], ["habits", "Habits"]] as const;
const LAG_KEY = "bumble-q-lips";
const TAPS = [["1", "Once"], ["2", "Twice"], ["3", "Three times"]];
const HOME = "The home";
const PAD = [
  { move: "up", label: "Look up", sign: "▲" }, { move: "left", label: "Look left", sign: "◀" }, { move: "me", label: "Look at me", sign: "●" },
  { move: "right", label: "Look right", sign: "▶" }, { move: "down", label: "Look down", sign: "▼" },
];
const SWITCHES: { key: "chatty" | "idle_motion" | "sounds"; label: string; hint: string }[] = [
  { key: "chatty", label: "Start conversations", hint: "I say something when I see you and it is quiet." },
  { key: "idle_motion", label: "Fidget", hint: "I move my head a little when nobody talks." },
  { key: "sounds", label: "Chirps and crying", hint: "Little sounds besides my voice." },
];
const SLIDERS: { key: "fidget_every" | "chat_every" | "sleepy_after" | "happy_for"; label: string; max: number; step: number }[] = [
  { key: "fidget_every", label: "How often I fidget: one small move about every", max: 60, step: 1 },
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
  const [tab, setTab] = useState<(typeof TABS)[number][0]>("talk");
  const [now, setNow] = useState<{ doing: Doing; mood: Mood } | null>(null);
  const [lag, setLag] = useState(() => typeof window === "undefined" ? LAG : Number(localStorage.getItem(LAG_KEY) ?? LAG));
  const alive = useRef(true);
  const hears = useRef<((shape: Shape) => void) | null>(null);
  const listen = useCallback((hear: (shape: Shape) => void) => { hears.current = hear; return () => { hears.current = null; }; }, []);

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

  // Each change comes at once over the live line; the words that go with it are fetched right away.
  useEffect(() => follow((shape) => hears.current?.(shape), (change) => { setNow(change); void load(); }), [load]);

  const act = async (what: string, given?: object) => {
    setError(null);
    try { await tell(what, given); await load(); return true; }
    catch (e) { setError(e instanceof Error ? e.message : "That did not work."); return false; }
  };
  const owner = !!me.data && me.data.role !== "viewer";
  const asleep = !pet;
  const doing = now?.doing ?? pet?.doing, mood = now?.mood ?? pet?.mood;

  return (
    <Shell>
      <div className="head">
        <div><h1>Bumble Q</h1><p className="small muted">Talk to him, see what he sees and look after his memory.</p></div>
        <button aria-pressed={guest} onClick={() => setGuest(!guest)}>{guest ? "Guest view is on" : "Guest view"}</button>
      </div>
      {guest && <p className="notice guest-note">Showing him to someone? His camera, conversations, memories and faces are hidden.</p>}

      <section className={`stagecard is-${asleep ? "asleep" : mood}`} aria-label="Bumble Q now">
        <button className="poke" disabled={asleep || !owner} onClick={() => act("tap", { text: "1" })} aria-label="Tap Bumble Q on the head">
          <Face mood={mood ?? "sleepy"} doing={doing} asleep={asleep} listen={listen} lag={lag} />
        </button>
        <div className="stagetext">
          {asleep ? (
            problem && problem.status !== 0 ? <><h2>I can’t show you that</h2><p>{problem.message}</p></> :
            problem ? <><h2>Shh, I’m asleep</h2><p>Double-click “Bumble Q” on your computer to wake me. This page wakes up with me.</p></> :
            <h2>Looking for Bumble Q</h2>
          ) : <>
            <p className="now"><span className={`dot${doing === "resting" ? "" : " on"}`} />{pet.private ? "Privacy mode" : DOES[doing ?? pet.doing]}</p>
            <h2>{pet.saying && !guest ? `“${pet.saying}”` : doing === "resting" ? "Zzz. Say my name to wake me" : FEELS[mood ?? pet.mood]}</h2>
            <dl className="stats">
              <div><dt>Awake for</dt><dd>{ago(pet.awake_seconds)}</dd></div><div><dt>Times I spoke</dt><dd>{pet.replies}</dd></div>
              <div><dt>Cried</dt><dd>{pet.cries}</dd></div><div><dt>Head taps</dt><dd>{pet.taps}</dd></div>
            </dl>
            {!pet.eyes && !pet.private && <p className="facts">I can’t see right now. Check my camera.</p>}
          </>}
          {!asleep && <p className="small poke-hint">Press the button on my head. Once.</p>}
        </div>
      </section>
      <p className="err live-err" role="alert">{error}</p>

      {pet && <>
        <div className="tabs" role="tablist" aria-label="Parts of this page" onKeyDown={(e) => {
          const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
          if (!step) return;
          const next = TABS[(TABS.findIndex(([key]) => key === tab) + step + TABS.length) % TABS.length][0];
          setTab(next); document.getElementById(`tab-${next}`)?.focus();
        }}>
          {TABS.map(([key, label]) => <button key={key} id={`tab-${key}`} role="tab" aria-selected={tab === key} aria-controls="panel" tabIndex={tab === key ? 0 : -1} onClick={() => setTab(key)}>{label}</button>)}
        </div>
        <div id="panel" role="tabpanel" aria-labelledby={`tab-${tab}`}>
        {tab === "talk" && <><div className="bumble-grid">
          <Chat pet={pet} guest={guest} owner={owner} act={act} />
          <div className="stack">
            <section className="card" aria-label="Feelings and tricks">
              <h2>Play with me</h2>
              <div className="row chips">
                {[...TRICKS, ...MORE].map((t) => <button key={t.label} disabled={!owner} onClick={() => act("ask", { text: t.ask })}>{t.label}</button>)}
                <button disabled={!owner} onClick={() => act("ring")}>Ring my phone</button>
              </div>
              <h2>Routines</h2>
              <div className="row chips">
                {ROUTINES.map((r) => <button key={r.label} disabled={!owner || (r.moves && pet.private)} onClick={async () => {
                  for (const [what, given] of r.steps) if (!(await act(what, given))) return;
                }}>{r.label}</button>)}
              </div>
              <h2>Press the button on my head</h2>
              <div className="row chips">
                {TAPS.map(([times, label]) => <button key={times} disabled={!owner} onClick={() => act("tap", { text: times })}>{label}</button>)}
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

        <How doing={doing ?? pet.doing} /></>}

        {tab === "senses" && <div className="bumble-grid">
          <Eyes pet={pet} guest={guest} />
          <Day pet={pet} />
        </div>}
        {tab === "memory" && <div className="bumble-grid">
          <Memories pet={pet} guest={guest} owner={owner} act={act} />
          {!guest && <People pet={pet} owner={owner} act={act} />}
        </div>}
        {tab === "habits" && <div className="bumble-grid">
          <HabitsCard habits={pet.settings} limits={pet.limits} owner={owner} act={act} />
          <div className="stack">
            {!guest && <Announcements pet={pet} owner={owner} act={act} />}
            <section className="card" aria-label="Lip timing">
              <h2>Lip timing</h2>
              <label className="slider">
                <span>Lips wait for my voice<b className="num">{(lag / 1000).toFixed(2)} s</b></span>
                <input type="range" min={0} max={1500} step={50} value={lag} onChange={(e) => { setLag(Number(e.target.value)); localStorage.setItem(LAG_KEY, e.target.value); }} />
              </label>
              <p className="small muted">My voice comes from the camera’s speaker a moment late. If my lips move too early, raise this. If they are late, lower it. It is kept in this browser.</p>
            </section>
          </div>
        </div>}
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
      {!guest && pet.talk.length > 0 && (
        <div className="row"><button className="link small" onClick={() => download("bumble-q-conversation.txt", pet.talk.map((t) => `${t.who}: ${t.text}`).join("\n"), "text/plain")}>Save this conversation</button></div>
      )}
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
  const [whose, setWhose] = useState("");
  const [editing, setEditing] = useState<{ old: string; now: string } | null>(null);
  if (guest) return (
    <section className="card" aria-label="His memory"><h2>What I remember</h2>
      <p className="big num">{pet.memories.length}</p><p className="muted">things people taught me, and {pet.faces.length} {pet.faces.length === 1 ? "face" : "faces"}. They are private.</p>
    </section>
  );
  const people = pet.known ?? [];
  const person = people.find((p) => p.name === whose);
  const about = new Set(people.flatMap((p) => p.facts));
  const mine = pet.memories.filter((m) => !whose || (person ? person.facts.includes(m.fact) : !about.has(m.fact)));
  const shown = mine.filter((m) => m.fact.toLowerCase().includes(find.toLowerCase())).reverse();
  const teach = async (e: React.FormEvent) => { e.preventDefault(); if (await act("teach", { text: fact })) setFact(""); };
  const correct = async (e: React.FormEvent) => {
    e.preventDefault();
    if (editing && (editing.now.trim() === editing.old || await act("correct", { text: editing.old, to: editing.now }))) setEditing(null);
  };
  return (
    <section className="card" aria-label="His memory">
      <h2>What I remember</h2>
      <form className="row send" onSubmit={teach}>
        <input aria-label="Something to teach him" placeholder="Teach me something" value={fact} maxLength={300} required disabled={!owner} onChange={(e) => setFact(e.target.value)} />
        <button className="primary" disabled={!owner || !fact.trim()}>Teach me</button>
      </form>
      {people.length > 0 && (
        <div className="row chips" role="group" aria-label="Whose memories">
          {["", ...people.map((p) => p.name), HOME].map((name) => (
            <button key={name || "all"} aria-pressed={whose === name} onClick={() => setWhose(name)}>{name || "All"}</button>
          ))}
        </div>
      )}
      {pet.memories.length > 5 && <input type="search" aria-label="Search his memories" placeholder={`Search ${mine.length} memories`} value={find} onChange={(e) => setFind(e.target.value)} />}
      {pet.review && <ToReview review={pet.review} owner={owner} act={act} />}
      <ul className="memories" tabIndex={0} aria-label="Memories">
        {shown.map((m, i) => editing?.old === m.fact ? (
          <li key={m.fact}>
            <form className="row send edit" onSubmit={correct}>
              <input aria-label="Correct this memory" autoFocus value={editing.now} maxLength={300} required onChange={(e) => setEditing({ ...editing, now: e.target.value })} />
              <button className="primary">Save</button><button type="button" onClick={() => setEditing(null)}>Cancel</button>
            </form>
          </li>
        ) : (
          <li key={m.fact}>
            <span>{m.fact}{(m.since || m.private) && <small>{[m.since, m.private && "private", m.pinned && "pinned", m.tier === "session" && "heard once, not kept yet"].filter(Boolean).join(", ")}</small>}</span>
            {m.id && m.tier === "session" && <button disabled={!owner} aria-label={`Keep: ${m.fact}`} onClick={() => act("review", { text: m.id, how: "keep" })}>Keep</button>}
            {m.id && m.tier !== "session" && <button disabled={!owner} aria-label={`${m.pinned ? "Unpin" : "Pin"}: ${m.fact}`} onClick={() => act("review", { text: m.id, how: m.pinned ? "unpin" : "pin" })}>{m.pinned ? "Unpin" : "Pin"}</button>}
            <button disabled={!owner} aria-label={`Correct: ${m.fact}`} onClick={() => setEditing({ old: m.fact, now: m.fact })}>Edit</button>
            <Sure key={`${i}`} label="Forget" about={m.fact} disabled={!owner} onSure={() => act("forget", { text: m.fact })} />
          </li>
        ))}
        {shown.length === 0 && <li className="muted">{find ? "I don’t remember anything like that." : "Nothing yet. Teach me!"}</li>}
      </ul>
      <div className="row chips">
        <button onClick={() => download("bumble-q-memories.json", JSON.stringify({ memories: pet.memories, people, talks: pet.summaries ?? [] }, null, 1), "application/json")}>Download a backup</button>
      </div>
      <p className="small muted fine">When you talk to me, your words go to DeepSeek, the service that writes my answers, together with the few memories that fit the moment. Faces and voices stay on this computer.</p>
    </section>
  );
}

function ToReview({ review, owner, act }: { review: Review; owner: boolean; act: Act }) {
  const decide = (m: Memory, how: string) => act("review", { text: m.id, how });
  const { conflicts, quarantined, replaced } = review;
  return (
    <>
      {conflicts.length > 0 && (
        <details open>
          <summary>Which is right? ({conflicts.length})</summary>
          <ul className="memories" aria-label="Memories that disagree">
            {conflicts.map(([one, other]) => (
              <li key={`${one.id}-${other.id}`} className="pair">
                <div><span>{one.fact}<small>{one.since}</small></span><button disabled={!owner} aria-label={`This is right: ${one.fact}`} onClick={() => decide(one, "keep")}>This one</button></div>
                <div><span>{other.fact}<small>{other.since}</small></span><button disabled={!owner} aria-label={`This is right: ${other.fact}`} onClick={() => decide(other, "keep")}>This one</button></div>
                <button disabled={!owner} aria-label={`Both are right: ${one.fact} ${other.fact}`} onClick={() => decide(one, "both")}>Both</button>
              </li>
            ))}
          </ul>
        </details>
      )}
      {quarantined.length > 0 && (
        <details>
          <summary>Not sure I heard right ({quarantined.length})</summary>
          <p className="small muted">I do not use these. Keep the ones that are true; the rest go by themselves.</p>
          <ul className="memories" aria-label="Memories I am not sure of">
            {quarantined.map((m) => (
              <li key={m.id}>
                <span>{m.fact}<small>{[m.review_reason, m.pinned ? "pinned" : m.expires_at && `goes on ${m.expires_at.slice(0, 10)}`].filter(Boolean).join(", ")}</small></span>
                <button disabled={!owner} aria-label={`Keep: ${m.fact}`} onClick={() => decide(m, "keep")}>Keep</button>
                <Sure label="Forget" about={m.fact} disabled={!owner} onSure={() => decide(m, "forget")} />
              </li>
            ))}
          </ul>
        </details>
      )}
      {replaced.length > 0 && (
        <details>
          <summary>Replaced or merged ({replaced.length})</summary>
          <ul className="memories" aria-label="Memories that were replaced or merged">
            {replaced.map((m) => (
              <li key={m.id}>
                <span>{m.fact}<small>{m.status === "merged" ? "merged into" : "replaced by"}: {m.by || "a memory that is gone"}</small></span>
                <button disabled={!owner} aria-label={`Bring back: ${m.fact}`} onClick={() => decide(m, "restore")}>Bring back</button>
                <Sure label="Forget" about={m.fact} disabled={!owner} onSure={() => decide(m, "forget")} />
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}

function People({ pet, owner, act }: { pet: Pet; owner: boolean; act: Act }) {
  const people = pet.known ?? pet.faces.map((f) => ({ name: f.name, bn: f.bangla, first: "", last: "", face: true, voice: false, owner: false, facts: [] }));
  return (
    <section className="card" aria-label="People he knows">
      <h2>People I know</h2>
      <ul className="memories people">
        {people.map((p) => (
          <li key={p.name}>
            <span>
              <b>{p.name}</b>{p.bn && p.bn !== p.name && ` (${p.bn})`}{p.owner && <i className="chip friend">my owner</i>}
              <small>{[p.face && "I know the face", p.voice && "I know the voice", `${p.facts.length} ${p.facts.length === 1 ? "memory" : "memories"}`, p.last && `last met ${p.last}`].filter(Boolean).join(", ")}</small>
            </span>
            {pet.known && !p.owner && <button disabled={!owner} onClick={() => act("owner", { text: p.name })}>Make my owner</button>}
            <Sure label="Forget" sure="Forget everything?" about={p.name} disabled={!owner} onSure={() => act(pet.known ? "forget-person" : "forget-face", { text: p.name })} />
          </li>
        ))}
        {people.length === 0 && <li className="muted">Nobody yet. Stand in front of me, and I will ask your name.</li>}
      </ul>
      <p className="small muted fine">I ask new people for their name, and remember a face or a voice only after they say yes. Forgetting someone removes their face, voice, memories and talks. Memories that say “the owner” belong to whoever you choose as my owner.</p>
    </section>
  );
}

function Announcements({ pet, owner, act }: { pet: Pet; owner: boolean; act: Act }) {
  const [line, setLine] = useState("");
  const keep = async (e: React.FormEvent) => { e.preventDefault(); if (await act("keep-line", { text: line })) setLine(""); };
  return (
    <section className="card" aria-label="Announcements">
      <h2>Announcements</h2>
      <ul className="memories">
        {(pet.lines ?? []).map((text) => (
          <li key={text}><span>{text}</span>
            <button className="primary" disabled={!owner} aria-label={`Say: ${text}`} onClick={() => act("say", { text })}>Say it</button>
            <Sure label="Remove" about={text} disabled={!owner} onSure={() => act("drop-line", { text })} />
          </li>
        ))}
        {!pet.lines?.length && <li className="muted">Save something you say often, and I will say it with one press.</li>}
      </ul>
      <form className="row send" onSubmit={keep}>
        <input aria-label="A new announcement" placeholder="Dinner is ready!" value={line} maxLength={300} required disabled={!owner || !pet.lines} onChange={(e) => setLine(e.target.value)} />
        <button className="primary" disabled={!owner || !line.trim()}>Save</button>
      </form>
    </section>
  );
}

/** A button that asks once more before it does something that cannot be undone. */
function Sure({ label, sure = `Really ${label.toLowerCase()}?`, about, disabled, onSure }: {
  label: string; sure?: string; about: string; disabled: boolean; onSure: () => void;
}) {
  const [asked, setAsked] = useState(false);
  return asked
    ? <button className="danger" autoFocus onBlur={() => setAsked(false)} onClick={() => { setAsked(false); onSure(); }}>{sure}</button>
    : <button disabled={disabled} aria-label={`${label}: ${about}`} onClick={() => setAsked(true)}>{label}</button>;
}

function download(name: string, text: string, type: string) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], { type }));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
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
      {SLIDERS.filter((s) => now[s.key] !== undefined).map((s) => (
        <label key={s.key} className="slider">
          <span>{s.label}<b className="num">{length(Math.round(now[s.key] ?? 0))}</b></span>
          <input type="range" min={Math.max(limits[s.key]?.[0] ?? s.step, s.step)} max={Math.max(s.max, now[s.key] ?? 0)} step={s.step} value={now[s.key]} disabled={!owner}
            onChange={(e) => setDraft((d) => ({ ...d, [s.key]: Number(e.target.value) }))}
            onPointerUp={(e) => void save(s.key, Number(e.currentTarget.value))} onKeyUp={(e) => void save(s.key, Number(e.currentTarget.value))} />
        </label>
      ))}
    </section>
  );
}
