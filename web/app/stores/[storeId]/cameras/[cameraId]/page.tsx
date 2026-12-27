"use client";
import { useParams } from "next/navigation";
import { useMemo, useState } from "react";
import { Shell } from "@/components/Shell";
import { ZoneEditor } from "@/components/ZoneEditor";
import type { Camera, Heatmap, Me, Zone } from "@/lib/api";
import { useApi } from "@/lib/useApi";

const HEAT = [{ label: "Off", hours: 0 }, { label: "24 hours", hours: 24 }, { label: "7 days", hours: 168 }];

export default function CameraPage() {
  const { cameraId } = useParams<{ cameraId: string }>();
  const [hours, setHours] = useState(24);
  const me = useApi<Me>("/auth/me");
  const camera = useApi<Camera>(`/cameras/${cameraId}`);
  const zones = useApi<Zone[]>(`/cameras/${cameraId}/zones`);
  const heatPath = useMemo(() => {
    if (!hours) return null;
    const to = new Date();
    return `/cameras/${cameraId}/heatmap?from=${new Date(to.getTime() - hours * 3_600_000).toISOString()}&to=${to.toISOString()}`;
  }, [cameraId, hours]);
  const heat = useApi<Heatmap>(heatPath);
  const showHeat = hours > 0 && heat.data && heat.data.max > 0;

  return (
    <Shell>
      <div className="head">
        <div>
          <h1>{camera.data?.name ?? " "}</h1>
          <p className="small muted">This is what I see. Draw watch spots to tell me what to keep an eye on.</p>
        </div>
        <div className="row">
          <span className="small muted">Footprints</span>
          <div className="seg" role="group" aria-label="Footprints period">
            {HEAT.map((h) => (
              <button key={h.label} aria-pressed={h.hours === hours} onClick={() => setHours(h.hours)}>{h.label}</button>
            ))}
          </div>
        </div>
      </div>
      {camera.error && <p className="err">{camera.error}</p>}
      {camera.data && zones.data && (
        <ZoneEditor
          camera={camera.data}
          zones={zones.data}
          canEdit={me.data?.role !== "viewer"}
          heatmap={showHeat ? heat.data : null}
          onChanged={zones.reload}
        />
      )}
      {hours > 0 && (
        <div className="row small muted" style={{ marginTop: 10 }}>
          {showHeat
            ? <>Where people walked: <span>fewer</span><span className="ramp" /><span>more</span></>
            : heat.data && <>No footprints to show for this time yet.</>}
        </div>
      )}
    </Shell>
  );
}
