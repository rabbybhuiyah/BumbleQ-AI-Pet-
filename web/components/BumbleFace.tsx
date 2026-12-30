"use client";
import { useEffect, useRef } from "react";
import type { Doing, Mood } from "@/lib/pet";

const REACH = 5; // how far the pupil can wander
const MOUTH: Record<Mood, string> = {
  happy: "M39 72 Q48 83 57 72 Z", curious: "M42 74 Q48 79 54 74", alert: "M44 75 a4 4.5 0 1 0 8 0 a4 4.5 0 1 0 -8 0",
  sleepy: "M44 76 Q48 78 52 76", hurt: "M41 79 Q48 71 55 79",
};

/** Bumble Q, big and alive: his eye follows the pointer, and his face shows his mood. */
export function BumbleFace({ mood, doing, asleep }: { mood: Mood; doing?: Doing; asleep: boolean }) {
  const svg = useRef<SVGSVGElement>(null);
  const pupil = useRef<SVGGElement>(null);
  useEffect(() => {
    const look = (e: PointerEvent) => {
      const box = svg.current?.getBoundingClientRect();
      if (!box || !pupil.current) return;
      const x = e.clientX - (box.left + box.width * 0.48), y = e.clientY - (box.top + box.height * 0.47);
      const far = Math.hypot(x, y) || 1, step = Math.min(REACH, far / 30);
      pupil.current.style.transform = `translate(${(x / far) * step}px, ${(y / far) * step}px)`;
    };
    window.addEventListener("pointermove", look);
    return () => window.removeEventListener("pointermove", look);
  }, []);
  const shut = asleep || doing === "resting";
  const face = shut ? "sleepy" : mood;
  return (
    <svg ref={svg} className={`bumble is-${face}${doing === "speaking" && !shut ? " speaks" : ""}${shut ? "" : " awake"}`}
      viewBox="0 0 100 100" aria-hidden="true">
      <g className="tail" fill="none" stroke="#f0a92e" strokeWidth="6" strokeLinecap="round">
        <circle cx="85" cy="71" r="8" /><path d="M88 75 L95 83" />
      </g>
      <path className="ear left" d="M25 30 C6 26 2 48 10 62 C16 70 26 62 27 48 Z" />
      <path className="ear right" d="M71 30 C90 26 94 44 87 56 C81 64 71 58 69 46 Z" />
      <rect x="17" y="20" width="62" height="66" rx="30" fill="#7c4fd0" />
      <ellipse cx="48" cy="77" rx="19" ry="8" fill="#a988e6" />
      <circle cx="48" cy="47" r="22" fill="#fff6e3" />
      {shut ? <path d="M34 48 Q48 59 62 48" fill="none" stroke="#2b1a4a" strokeWidth="5" strokeLinecap="round" /> : (
        <g className="eye">
          <g ref={pupil} className="pupil">
            <circle cx="48" cy="47" r={mood === "alert" ? 16 : 14} fill="#2b1a4a" />
            <circle cx="48" cy="47" r="7" fill="#f0a92e" /><circle cx="53" cy="41" r="4" fill="#fff" />
          </g>
          {mood === "hurt" && <path d="M26.4 42 A22.6 22.6 0 0 1 69.6 42 Q48 26 26.4 42 Z" fill="#5f38ad" />}
        </g>
      )}
      <path className="mouth" d={MOUTH[face]} fill={face === "happy" || face === "alert" ? "#2b1a4a" : "none"}
        stroke="#2b1a4a" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
      {!shut && mood === "hurt" && <g fill="#7cc4ff"><path className="tear" d="M34 62 q-4 6 0 8 q4 -2 0 -8" /><path className="tear late" d="M62 62 q-4 6 0 8 q4 -2 0 -8" /></g>}
      {shut && <g className="snore" fill="currentColor" fontSize="11" fontWeight="700"><text x="74" y="22">z</text><text x="82" y="13">z</text></g>}
    </svg>
  );
}
