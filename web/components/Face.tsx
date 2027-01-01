"use client";
import { memo, useEffect, useId, useRef, useState } from "react";
import { LAG, type Shape } from "@/lib/pet";

/**
 * Bumble Q's face: a very small, fluffy puppy with a Q on his collar. It is one small drawing, and only a few numbers in
 * it change, so it costs almost nothing and moves the moment he does. Nothing runs while he is still.
 */
type Pose = {
  open: number; wide: number; // the mouth, 0 to 1
  smile: number; // corners up (1) or down (-1)
  lid: number; // eyes open (0) or shut (1)
  brow: number; slant: number; // brows up, and their inner ends up (1) or down (-1)
  x: number; y: number; // where he looks, -1 to 1
  tilt: number; blush: number; eye: number; tear: number;
};
const CALM: Pose = { open: 0, wide: 0.6, smile: 0.7, lid: 0, brow: 0, slant: 0.15, x: 0, y: 0, tilt: 0, blush: 0.4, eye: 1, tear: 0 };
const MOODS: Record<string, Partial<Pose>> = {
  happy: { open: 0.62, wide: 0.85, smile: 1, brow: 0.5, blush: 0.9 },
  curious: { open: 0.12, smile: 0.75, brow: 0.55, tilt: -4, eye: 1.04 },
  alert: { open: 0.42, wide: 0.12, smile: 0.1, brow: 1, eye: 1.13 },
  sleepy: { lid: 0.52, smile: 0.35, brow: -0.25, tilt: 5, blush: 0.45 },
  hurt: { open: 0.1, wide: 0.5, smile: -0.8, lid: 0.12, brow: 0.3, slant: 1, y: 0.25, tear: 1 },
  annoyed: { wide: 0.3, smile: -0.35, lid: 0.3, brow: -0.7, slant: -1, blush: 0.95 },
};

function pose(mood: string, doing?: string, asleep = false): Pose {
  if (asleep || doing === "resting") return { ...CALM, lid: 1, smile: 0.5, wide: 0.4, tilt: 7, brow: -0.1 };
  const now = { ...CALM, ...(MOODS[mood] ?? MOODS.curious) };
  if (doing === "thinking") return { ...now, x: 0.6, y: -0.8, tilt: 5, open: 0, wide: 0.3, brow: 0.7 };
  // While he talks the sound shapes the mouth, so it starts from shut.
  if (doing === "speaking") return { ...now, open: 0 };
  return doing === "listening" ? { ...now, tilt: now.tilt - 3, brow: now.brow + 0.25 } : now;
}

/** A puppy's lips: two soft bumps under the nose, and one line for the lower lip. */
function lips(p: Pose) {
  const half = 20 + p.wide * 28, up = 262 - p.smile * 9, top = 259, low = 261 + p.open * 44 + Math.max(p.smile, 0) * 2;
  const bump = 268 + p.smile * 3, aim = (4 * low - up) / 3; // where the curve must aim to pass through its middle
  return `M${200 - half} ${up}Q${200 - half * 0.5} ${bump + 4} 200 ${top}Q${200 + half * 0.5} ${bump + 4} ${200 + half} ${up}C${200 + half * 0.66} ${Math.max(aim, bump)} ${200 - half * 0.66} ${Math.max(aim, bump)} ${200 - half} ${up}Z`;
}
const brow = (side: -1 | 1, p: Pose) => {
  const y = 126 - p.brow * 9, lean = p.slant * 8;
  return `M${200 + side * 72} ${y + 4 + lean * 0.5}Q${200 + side * 58} ${y - 6} ${200 + side * 42} ${y + 2 - lean}`;
};
/** His ears lift when he is surprised and hang when he is sad. */
const ear = (side: -1 | 1, p: Pose) => `rotate(${side * (4 - p.brow * 15 + Math.max(p.slant - 0.3, 0) * 10)} ${200 + side * 88} 104)`;

/** The line above an open eye goes as the lid comes down. */
const rim = (lid: number) => Math.max(0, 1 - lid * 2.2);
/** Shut eyes are only a small curve each. */
const shut = (lid: number) => lid > 0.9;

const KEYS = Object.keys(CALM) as (keyof Pose)[];

/** `listen` hands over his mouth shapes as they arrive. Without a size he fills the space around him. */
function Face({ mood = "curious", doing, asleep = false, size, quiet = false, listen, lag = LAG }: {
  mood?: string; doing?: string; asleep?: boolean; size?: number; quiet?: boolean;
  listen?: (hear: (shape: Shape) => void) => () => void; lag?: number;
}) {
  const id = useId().replace(/\W/g, "");
  const svg = useRef<SVGSVGElement>(null);
  const still = size !== undefined && size < 60;
  const [first] = useState(() => pose(mood, doing, asleep)); // later changes go straight to the drawing
  const aim = useRef<(next: Pose, talking: boolean) => void>(null);

  useEffect(() => {
    const root = svg.current;
    if (!root) return;
    const part = (name: string) => root.querySelectorAll<SVGElement>(`[data-p="${name}"]`);
    const parts = Object.fromEntries(["mouth", "browL", "browR", "eyes", "lid", "ball", "head", "blush", "tear", "tongue", "rim", "awake", "shut", "earL", "earR"].map((n) => [n, part(n)]));
    const set = (name: string, key: string, value: string) => parts[name].forEach((el) => el.setAttribute(key, value));
    const now = { ...first };
    let goal = { ...first }, talking = false, blink = 0, frame = 0, last = 0, heard = -1e9;
    let voice: (Shape & { due: number })[] = [], sound: Shape = { open: 0, wide: 0 }, look = { x: 0, y: 0 };

    const draw = () => {
      const d = lips(now), lid = Math.max(now.lid, blink);
      set("mouth", "d", d);
      set("browL", "d", brow(-1, now)); set("browR", "d", brow(1, now));
      set("eyes", "transform", `translate(200 188) scale(${now.eye}) translate(-200 -188)`);
      set("lid", "transform", `translate(0 ${-104 + lid * 104})`);
      set("rim", "opacity", String(rim(lid))); set("awake", "opacity", shut(lid) ? "0" : "1"); set("shut", "opacity", shut(lid) ? "1" : "0");
      set("ball", "transform", `translate(${now.x * 9} ${now.y * 9})`);
      set("head", "transform", `rotate(${now.tilt} 200 300)`);
      set("blush", "opacity", String(now.blush)); set("tear", "opacity", String(now.tear));
      set("tongue", "cy", String(272 + now.open * 33)); set("earL", "transform", ear(-1, now)); set("earR", "transform", ear(1, now));
    };
    const step = (time: number) => {
      const dt = Math.min(time - last, 50);
      last = time;
      while (voice[0] && voice[0].due <= time) sound = voice.shift()!;
      const speaking = voice.length > 0 || sound.open > 0;
      if (time - heard < 7000) { /* his real voice shapes the mouth */ }
      else if (talking) { // no live sound from an older Bumble Q: move the lips like talking
        const beat = Math.sin(time / 62) * Math.sin(time / 141) + 0.35;
        sound = { open: Math.max(0, beat) * 0.75, wide: 0.5 + Math.sin(time / 190) * 0.4 };
      } else if (!voice.length) sound = { open: 0, wide: 0 };
      let moving = speaking || talking;
      for (const key of KEYS) {
        let to = goal[key];
        if (key === "open" && (speaking || talking)) to = sound.open;
        else if (key === "wide" && sound.open > 0) to = sound.wide;
        else if (key === "x") to += look.x; else if (key === "y") to += look.y;
        // Lips are quick, and open faster than they close. The rest of him is soft.
        const ms = key === "open" ? (to > now.open ? 22 : 42) : key === "wide" ? 45 : key === "x" || key === "y" ? 70 : 130;
        now[key] += (to - now[key]) * (1 - Math.exp(-dt / ms));
        if (Math.abs(to - now[key]) > 0.004) moving = true; else now[key] = to;
      }
      draw();
      frame = moving || voice.length ? requestAnimationFrame(step) : 0;
    };
    const wake = () => { if (!frame) { last = performance.now() - 16; frame = requestAnimationFrame(step); } };
    aim.current = (next, talks) => { goal = next; talking = talks; wake(); };
    if (still) { aim.current = (next) => { Object.assign(now, next); draw(); }; return; }

    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let blinking: ReturnType<typeof setTimeout>;
    const blinks = () => {
      blink = 1; wake();
      blinking = setTimeout(() => { blink = 0; wake(); blinking = setTimeout(blinks, 2200 + Math.random() * 3200); }, 110);
    };
    const follow = (e: PointerEvent) => {
      const box = root.getBoundingClientRect();
      const x = (e.clientX - box.left - box.width / 2) / 420, y = (e.clientY - box.top - box.height * 0.45) / 420;
      look = { x: Math.max(-1, Math.min(1, x)), y: Math.max(-1, Math.min(1, y)) };
      wake();
    };
    if (!calm) { blinking = setTimeout(blinks, 1500); window.addEventListener("pointermove", follow, { passive: true }); }
    const deaf = listen?.((shape) => {
      heard = performance.now();
      const due = heard + lag;
      if (voice.length > 400) voice = [];
      voice.push({ ...shape, due });
      wake();
    });
    return () => { cancelAnimationFrame(frame); frame = 0; clearTimeout(blinking!); window.removeEventListener("pointermove", follow); deaf?.(); };
  }, [first, listen, lag, still]);

  useEffect(() => { aim.current?.(pose(mood, doing, asleep), doing === "speaking"); }, [mood, doing, asleep, listen, lag]);

  const word = asleep || doing === "resting" ? "asleep" : doing === "speaking" ? `${mood}, talking` : mood;
  const url = (name: string) => `url(#${id}${name})`;
  const fur = url("fur"), mouth = lips(first);
  const eye = (cx: number, name: string, lid: string) => (
    <>
      <g data-p="awake" opacity={shut(first.lid) ? 0 : 1} clipPath={url(name)}>
        <ellipse cx={cx} cy={188} rx={44} ry={49} fill="#fff" />
        <g data-p="ball">
          <circle cx={cx} cy={190} r={41} fill={url("iris")} /><circle cx={cx} cy={189} r={26} fill="#1c0f0a" />
          <circle cx={cx + 13} cy={172} r={14.5} fill="#fff" /><circle cx={cx - 15} cy={207} r={7.5} fill="#fff" opacity={0.92} /><circle cx={cx - 15} cy={178} r={3.6} fill="#fff" opacity={0.85} />
        </g>
        <g data-p="lid" transform={`translate(0 ${-104 + first.lid * 104})`}>
          <path d={`M${cx - 48} 120V212Q${cx} 264 ${cx + 48} 212V120Z`} fill={lid} /><path d={`M${cx - 46} 212Q${cx} 262 ${cx + 46} 212`} className="lash" />
        </g>
      </g>
      <path d={`M${cx - 43} 176C${cx - 36} 128 ${cx + 36} 128 ${cx + 43} 176`} data-p="rim" opacity={rim(first.lid)} className="rim" />
      <path d={`M${cx - 34} 190Q${cx} 224 ${cx + 34} 190`} data-p="shut" opacity={shut(first.lid) ? 1 : 0} className="rim" />
    </>
  );
  return (
    <svg ref={svg} className={`face${still ? " still" : ""}${asleep || doing === "resting" ? " naps" : ""}${mood === "happy" && !asleep ? " cheers" : ""}`}
      viewBox="0 0 400 400" width={size ?? "100%"} height={size ?? undefined} role={quiet ? undefined : "img"}
      aria-hidden={quiet || undefined} aria-label={quiet ? undefined : `Bumble Q, ${word}`}>
      <defs>
        <radialGradient id={`${id}fur`} cx="0.45" cy="0.25" r="0.85"><stop offset="0" stopColor="#fffaf0" /><stop offset="0.6" stopColor="#ffe9c9" /><stop offset="1" stopColor="#f3c88f" /></radialGradient>
        <linearGradient id={`${id}ear`} x2="0.2" y2="1"><stop offset="0" stopColor="#d9924e" /><stop offset="1" stopColor="#a9612c" /></linearGradient>
        <radialGradient id={`${id}iris`} cx="0.5" cy="0.8" r="0.7"><stop offset="0" stopColor="#c67a3c" /><stop offset="1" stopColor="#4a2412" /></radialGradient>
        <radialGradient id={`${id}rose`}><stop offset="0" stopColor="#ff8b8b" stopOpacity="0.8" /><stop offset="1" stopColor="#ff8b8b" stopOpacity="0" /></radialGradient>
        <clipPath id={`${id}l`}><ellipse cx={138} cy={188} rx={44} ry={49} /></clipPath>
        <clipPath id={`${id}r`}><ellipse cx={262} cy={188} rx={44} ry={49} /></clipPath>
        <clipPath id={`${id}m`}><path data-p="mouth" d={mouth} /></clipPath>
      </defs>
      <g className="breath">
        <path className="wag" d="M258 398C300 396 322 372 318 338c-1-14 16-18 24-6 20 28 8 62-22 76-20 9-50 6-62-10z" fill={url("ear")} />
        <path d="M122 400C116 348 148 306 200 306s84 42 78 94z" fill={fur} /><path d="M162 400c-4-32 12-54 38-54s42 22 38 54z" fill="#fff" />
        <g className="arm left"><path d="M140 366Q96 370 74 334" /><g className="hand"><circle cx={66} cy={320} r={25} /><circle cx={45} cy={303} r={11} /><circle cx={64} cy={293} r={11} /><circle cx={84} cy={302} r={11} /><path d="M66 314c8 0 15 8 13 15-2 6-8 4-13 4s-11 2-13-4c-2-7 5-15 13-15z" /><circle className="pad" cx={46} cy={304} r={5} /><circle className="pad" cx={64} cy={295} r={5} /><circle className="pad" cx={83} cy={303} r={5} /></g></g>
        <g className="arm right"><path d="M260 366Q304 370 326 334" /><g className="hand"><circle cx={334} cy={320} r={25} /><circle cx={355} cy={303} r={11} /><circle cx={336} cy={293} r={11} /><circle cx={316} cy={302} r={11} /><path d="M334 314c8 0 15 8 13 15-2 6-8 4-13 4s-11 2-13-4c-2-7 5-15 13-15z" /><circle className="pad" cx={354} cy={304} r={5} /><circle className="pad" cx={336} cy={295} r={5} /><circle className="pad" cx={317} cy={303} r={5} /></g></g>
        <path d="M150 326q50 28 100 0" fill="none" stroke="#1374cf" strokeWidth={17} strokeLinecap="round" />
        <circle cx={200} cy={362} r={22} fill="#ffc83d" stroke="#e8a317" strokeWidth={3} /><path d="M200 352a9.500 9.500 0 1 0 .1 0M204 366l8 8" fill="none" stroke="#7a4a05" strokeWidth={5.5} strokeLinecap="round" />
        <g data-p="head" transform={`rotate(${first.tilt} 200 300)`}>
          <path d="M200 54C126 54 78 96 69 160c-2 18-8 30-19 41 11 0 16 3 18 8-3 12-5 21-13 31 12 0 19 2 25 9C97 296 142 322 200 322s103-26 120-73c6-7 13-9 25-9-8-10-10-19-13-31 2-5 7-8 18-8-11-11-17-23-19-41C322 96 274 54 200 54z" fill={fur} />
          <path d="M236 104C276 84 322 104 333 168c2 12 4 18 7 24-8 40-40 62-74 60-38-2-56-36-54-74 1-34 4-62 24-74z" fill="#e5a765" opacity={0.85} />
          <path d="M158 66c-4-20 4-36 20-44-2 12 0 20 6 26 2-20 14-34 32-38-6 12-6 22-2 30 8-10 18-14 30-12-10 8-12 18-10 30 6 2 10 6 12 12-28-10-60-12-88-4z" fill={url("ear")} />
          <g data-p="earL" transform={ear(-1, first)}><path className="flop" d="M128 76C86 62 38 86 20 142c-16 50-10 104 18 116 30 12 44-26 52-62 7-32 20-54 42-72 14-14 14-40-4-48z" fill={url("ear")} /><path d="M102 92C66 96 44 128 38 176" className="shine" /></g>
          <g data-p="earR" transform={ear(1, first)}><path className="flop" d="M272 76c42-14 90 10 108 66 16 50 10 104-18 116-30 12-44-26-52-62-7-32-20-54-42-72-14-14-14-40 4-48z" fill={url("ear")} /><path d="M298 92c36 4 58 36 64 84" className="shine" /></g>
          <path d="M200 216c30 0 72 14 76 46 2 32-36 52-76 52s-78-20-76-52c4-32 46-46 76-46z" fill="#fffdf8" />
          <g data-p="blush" opacity={first.blush}><circle cx={114} cy={252} r={27} fill={url("rose")} /><circle cx={286} cy={252} r={27} fill={url("rose")} /></g>
          <g data-p="eyes">{eye(138, "l", "#fff0d9")}{eye(262, "r", "#e9b377")}</g>
          <path data-p="browL" d={brow(-1, first)} className="brow" /><path data-p="browR" d={brow(1, first)} className="brow" />
          <g clipPath={url("m")}>
            <rect x={130} y={240} width={140} height={90} fill="#7c2230" />
            <ellipse data-p="tongue" cx={200} cy={272 + first.open * 33} rx={25} ry={21} fill="#ff8f9c" />
          </g>
          <path data-p="mouth" d={mouth} fill="none" stroke="#5b3320" strokeWidth={5.5} strokeLinejoin="round" strokeLinecap="round" />
          <path d="M200 246v13" stroke="#5b3320" strokeWidth={5.5} strokeLinecap="round" />
          <path d="M200 250c-8 0-25-12-25-22 0-9 11-12 25-12s25 3 25 12c0 10-17 22-25 22z" fill="#3a2018" /><ellipse cx={192} cy={224} rx={9} ry={4} fill="#fff" opacity={0.75} />
          <path data-p="tear" opacity={first.tear} d="M102 234c-9 13-12 19-12 25a12 12 0 0 0 24 0c0-6-3-12-12-25z" fill="#7cc8f5" />
        </g>
      </g>
      <g className="zzz" aria-hidden="true"><text x={306} y={96}>z</text><text x={330} y={66}>z</text><text x={352} y={38}>z</text></g>
    </svg>
  );
}
export default memo(Face);
