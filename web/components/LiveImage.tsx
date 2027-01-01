"use client";
import { useEffect, useState } from "react";

const RETRY_MS = 3000;

/** Shows the camera's newest frame, asking for the next one as soon as each arrives.
 *  Renders nothing while the edge agent on this computer cannot be reached. */
export function LiveImage({ url, alt, onStatus, everyMs = 0 }: { url: string; alt: string; onStatus: (ok: boolean) => void; everyMs?: number }) {
  const [src, setSrc] = useState<string | null>(null);

  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let n = 0;
    const next = () => {
      if (stopped) return;
      const img = new Image();
      img.onload = () => {
        if (stopped) return;
        setSrc(img.src);
        onStatus(true);
        if (everyMs) timer = setTimeout(next, everyMs); else next();
      };
      img.onerror = () => {
        if (stopped) return;
        setSrc(null);
        onStatus(false);
        timer = setTimeout(next, RETRY_MS);
      };
      img.src = `${url}?t=${Date.now()}-${n++}`;
    };
    next();
    return () => { stopped = true; clearTimeout(timer); };
  }, [url, onStatus, everyMs]);

  // eslint-disable-next-line @next/next/no-img-element -- live frames from the local agent
  return src ? <img src={src} alt={alt} draggable={false} /> : null;
}
