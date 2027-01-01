/** Bumble Q as a white robot puppy. The pictures are in public/puppy and move by themselves. */
const MOODS = ["happy", "curious", "alert", "sleepy", "hurt", "annoyed"];

/** Without a size he fills the space around him. `quiet` hides him from screen readers, where the words beside him say it all. */
export default function Puppy({ mood = "curious", doing, asleep = false, size, quiet = false }: {
  mood?: string; doing?: string; asleep?: boolean; size?: number; quiet?: boolean;
}) {
  const face = MOODS.includes(mood) ? mood : "curious";
  const file = asleep || doing === "resting" ? "asleep" : doing === "speaking" ? `${face}-talking` : face;
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img className="puppy" src={`/puppy/${file}.svg`} alt={quiet ? "" : `Bumble Q, ${file.replace("-", ", ")}`}
      width={size ?? 280} height={Math.round((size ?? 280) * 1.075)} style={size ? undefined : { width: "100%", height: "auto" }} draggable={false} />
  );
}
