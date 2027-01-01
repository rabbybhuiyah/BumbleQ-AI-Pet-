"use client";
import Link from "next/link";
import { useParams, usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import Face from "./Face";
import { api, type Camera, type Me, type Store } from "@/lib/api";
import { useApi } from "@/lib/useApi";

const ICONS = {
  smile: "M10 2.5a7.5 7.5 0 1 0 0 15 7.5 7.5 0 0 0 0-15ZM7.3 8v.6M12.7 8v.6M6.8 11.8c1.7 2.1 4.7 2.1 6.4 0",
  day: "M3 16.5h14M5 14v-4M8.3 14V6.5M11.7 14V9M15 14V4",
  live: "M3 6.5A1.5 1.5 0 0 1 4.5 5h7A1.5 1.5 0 0 1 13 6.5v7a1.5 1.5 0 0 1-1.5 1.5h-7A1.5 1.5 0 0 1 3 13.5zM13 9l4-2.5v7L13 11",
  eye: "M2.5 10c1.8-3 4.4-4.7 7.5-4.7s5.7 1.7 7.5 4.7c-1.8 3-4.4 4.7-7.5 4.7S4.3 13 2.5 10ZM10 7.7a2.3 2.3 0 1 0 0 4.6 2.3 2.3 0 0 0 0-4.6Z",
  home: "M3.5 9 10 3.5 16.5 9v7a.5.5 0 0 1-.5.5h-3.8V12H7.8v4.5H4a.5.5 0 0 1-.5-.5z",
  menu: "M3 5.5h14M3 10h14M3 14.5h14",
};
const Icon = ({ name }: { name: keyof typeof ICONS }) => <svg className="icon" viewBox="0 0 20 20" aria-hidden="true"><path d={ICONS[name]} /></svg>;

export function Shell({ children }: { children: React.ReactNode }) {
  const { storeId } = useParams<{ storeId?: string }>();
  const path = usePathname();
  const router = useRouter();
  const me = useApi<Me>("/auth/me");
  const stores = useApi<Store[]>("/stores");
  const cameras = useApi<Camera[]>(storeId ? `/stores/${storeId}/cameras` : null);
  const [menu, setMenu] = useState(false);

  const base = storeId ? `/stores/${storeId}` : null;
  const link = (href: string, text: string, icon: keyof typeof ICONS) => (
    <Link key={href} href={href} className={path === href ? "on" : ""} aria-current={path === href ? "page" : undefined} onClick={() => setMenu(false)}>
      <Icon name={icon} />{text}
    </Link>
  );

  return (
    <div className="shell">
      <header className="top">
        {base && <button className="menu" aria-label="Menu" aria-expanded={menu} aria-controls="nav" onClick={() => setMenu(!menu)}><Icon name="menu" /></button>}
        <div className="brand"><Face size={32} mood="happy" quiet />Bumble Q admin</div>
        {stores.data && stores.data.length > 0 && (
          <select aria-label="Home" value={storeId ?? ""} onChange={(e) => router.push(`/stores/${e.target.value}`)}>
            {stores.data.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        )}
        {me.data && (
          <details className="account">
            <summary aria-label="Your account"><span className="avatar">{me.data.email.slice(0, 1).toUpperCase()}</span></summary>
            <div className="flyout">
              <b>{me.data.org_name}</b><span className="small muted">{me.data.email}</span>
              <button onClick={async () => { await api("/auth/logout", { method: "POST" }); router.push("/login"); }}>Sign out</button>
            </div>
          </details>
        )}
      </header>
      {base && (
        <aside className={`side${menu ? " open" : ""}`} id="nav">
          <nav className="nav">
            {link(`${base}/bumble`, "Bumble Q", "smile")}
            {link(base, "My day", "day")}
            {link(`${base}/live`, "Live view", "live")}
            <div className="label">My eyes</div>
            {cameras.data?.map((c) => link(`${base}/cameras/${c.id}`, c.name, "eye"))}
            {cameras.data?.length === 0 && <span className="small muted none">No eyes yet</span>}
            <div className="label">Take care of me</div>
            {link(`${base}/settings`, "Home settings", "home")}
          </nav>
        </aside>
      )}
      <main className="main">{children}</main>
    </div>
  );
}
