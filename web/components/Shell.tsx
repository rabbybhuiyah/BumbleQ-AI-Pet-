"use client";
import Link from "next/link";
import { useParams, usePathname, useRouter } from "next/navigation";
import { Mascot } from "./Mascot";
import { api, type Camera, type Me, type Store } from "@/lib/api";
import { useApi } from "@/lib/useApi";

export function Shell({ children }: { children: React.ReactNode }) {
  const { storeId } = useParams<{ storeId?: string }>();
  const path = usePathname();
  const router = useRouter();
  const me = useApi<Me>("/auth/me");
  const stores = useApi<Store[]>("/stores");
  const cameras = useApi<Camera[]>(storeId ? `/stores/${storeId}/cameras` : null);

  const base = storeId ? `/stores/${storeId}` : null;
  const link = (href: string, text: string) => (
    <Link key={href} href={href} className={path === href ? "on" : ""}>{text}</Link>
  );

  return (
    <div className="shell">
      <aside className="side">
        <div className="brand"><Mascot size={34} />Bumble Q’s Brain</div>
        {stores.data && stores.data.length > 0 && (
          <select
            aria-label="Home"
            value={storeId ?? ""}
            onChange={(e) => router.push(`/stores/${e.target.value}`)}
          >
            {stores.data.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        )}
        {base && (
          <nav className="nav">
            {link(`${base}/bumble`, "Bumble Q")}
            {link(base, "My day")}
            {link(`${base}/live`, "Live view")}
            <div className="label">My eyes</div>
            {cameras.data?.map((c) => link(`${base}/cameras/${c.id}`, c.name))}
            {cameras.data?.length === 0 && <span className="small muted" style={{ padding: "4px 10px" }}>No eyes yet</span>}
            <div className="label">Take care of me</div>
            {link(`${base}/settings`, "Home settings")}
          </nav>
        )}
        <div className="foot small muted">
          {me.data && <div>{me.data.org_name}<br />{me.data.email}</div>}
          <button
            className="link"
            style={{ marginTop: 6 }}
            onClick={async () => { await api("/auth/logout", { method: "POST" }); router.push("/login"); }}
          >
            Sign out
          </button>
        </div>
      </aside>
      <main className="main">{children}</main>
    </div>
  );
}
