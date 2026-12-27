/** Bumble Q: a round plum robot with floppy ears, one big camera eye and a Q-shaped tail. */
export function Mascot({ size = 32, asleep = false }: { size?: number; asleep?: boolean }) {
  return (
    <svg className={asleep ? "mascot" : "mascot awake"} width={size} height={size} viewBox="0 0 100 100" aria-hidden="true">
      <g fill="none" stroke="#f0a92e" strokeWidth="6" strokeLinecap="round">
        <circle cx="85" cy="71" r="8" />
        <path d="M88 75 L95 83" />
      </g>
      <path d="M25 30 C6 26 2 48 10 62 C16 70 26 62 27 48 Z" fill="#4b2a86" />
      <path d="M71 30 C90 26 94 44 87 56 C81 64 71 58 69 46 Z" fill="#4b2a86" />
      <rect x="17" y="20" width="62" height="66" rx="30" fill="#7c4fd0" />
      <ellipse cx="48" cy="77" rx="19" ry="8" fill="#a988e6" />
      <circle cx="48" cy="47" r="22" fill="#fff6e3" />
      {asleep ? (
        <path d="M34 48 Q48 59 62 48" fill="none" stroke="#2b1a4a" strokeWidth="5" strokeLinecap="round" />
      ) : (
        <g className="eye">
          <circle cx="48" cy="47" r="14" fill="#2b1a4a" />
          <circle cx="48" cy="47" r="7" fill="#f0a92e" />
          <circle cx="53" cy="41" r="4" fill="#fff" />
        </g>
      )}
      <path d="M42 74 Q48 79 54 74" fill="none" stroke="#2b1a4a" strokeWidth="3.5" strokeLinecap="round" />
    </svg>
  );
}
