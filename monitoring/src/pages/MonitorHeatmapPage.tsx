import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { DataProvenanceBadge, EmptyState, Select } from "@frontend/components/ui";
import { getMockIncidentStore } from "@frontend/data/incidentsMock";
import type { IncidentSummary } from "@frontend/data/incidentsMock";
import { initialSites, initialSources } from "@frontend/data/sourcesMock";

type Rag = "green" | "amber" | "red";
type MatrixRow = { site: string; source: string; incidents1h: number; incidents24h: number; status: string; stale: boolean };
const openStatuses = ["new", "assigned", "acknowledged", "investigating", "escalated"];
const age = (iso: string | null) => iso ? Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000)) : null;
const ageText = (seconds: number | null) => seconds === null ? "No recent activity" : seconds < 60 ? `${seconds}s ago` : seconds < 3600 ? `${Math.floor(seconds / 60)}m ago` : `${Math.floor(seconds / 3600)}h ago`;
const ragFor = (items: IncidentSummary[]): Rag => items.some((i) => i.priority === "high" && i.status === "escalated") ? "red" : items.length > 0 ? "amber" : "green";

export function MonitorHeatmapPage() {
  const [params, setParams] = useSearchParams(); const selected = params.get("site") || ""; const [sort, setSort] = useState<"1h" | "24h">("1h");
  const incidents = getMockIncidentStore();
  const siteNames = [...new Set([...initialSites.map((s) => s.name), ...incidents.map((i) => i.site_name)])];
  const now = Date.now();
  const sites = siteNames.map((name) => {
    const items = incidents.filter((i) => i.site_name === name);
    const active = items.filter((i) => openStatuses.includes(i.status));
    const sources = initialSources.filter((source) => initialSites.find((site) => site.id === source.site_id)?.name === name);
    const activityTimes = items.map((i) => i.updated_at || i.created_at).sort();
    const lastActivity = activityTimes.length ? activityTimes[activityTimes.length - 1] : null;
    return { name, items, active, sourceCount: sources.length, lastActivity, rag: ragFor(active) };
  });
  const matrix: MatrixRow[] = initialSources.map((source) => {
    const site = initialSites.find((s) => s.id === source.site_id)?.name || "Unknown site";
    const sourceIncidents = incidents.filter((i) => i.source_name === source.label);
    const count = (hours: number) => sourceIncidents.filter((i) => now - new Date(i.created_at).getTime() <= hours * 3600000).length;
    const configured = source.status === "supported" && source.test_record?.passed === true;
    const status = configured ? "Active" : source.status === "testing" ? "Stale" : source.status === "unsupported" ? "Offline" : "Not configured";
    return { site, source: source.label, incidents1h: count(1), incidents24h: count(24), status, stale: status === "Stale" };
  }).filter((row) => !selected || row.site === selected).sort((a, b) => sort === "1h" ? b.incidents1h - a.incidents1h || b.incidents24h - a.incidents24h : b.incidents24h - a.incidents24h || b.incidents1h - a.incidents1h);
  const queue = useMemo(() => incidents.filter((i) => (!selected || i.site_name === selected) && openStatuses.includes(i.status)).sort((a,b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime()), [incidents, selected]);
  const allGreen = sites.length > 0 && sites.every((s) => s.rag === "green");
  const chooseSite = (name: string) => { const next = new URLSearchParams(params); if (name) next.set("site", name); else next.delete("site"); setParams(next); };
  return <main className="monitor-heatmap-page"><header className="monitor-source-heading"><div><div className="monitor-title-row"><h1>Site activity</h1><DataProvenanceBadge kind="Mock" /></div><p>Operational activity grouped by site and source. Counts are not threat scores.</p></div><Link className="text-link" to="/monitor">Live Operations</Link></header>{allGreen && <p className="heatmap-all-green">All sites normal.</p>}
    {sites.length === 0 ? <EmptyState title="No sites configured" description="Add a site before monitoring activity." action={<Link className="button button--primary button--sm" to="/sources">Add a site</Link>} /> : <><section className="heatmap-site-grid" aria-label="Activity by site">{sites.map((site) => <button type="button" key={site.name} className={`heatmap-site-card heatmap-site-card--${site.rag}${selected === site.name ? " is-selected" : ""}`} onClick={() => chooseSite(selected === site.name ? "" : site.name)} aria-pressed={selected === site.name}><span className="heatmap-site-name">{site.name}<i title={`RAG is based on active incident count and priority mix: red for an escalated high-priority incident, amber for any active incidents, green when no incidents are active.`} /></span><span className="heatmap-site-metrics"><span><strong>{site.sourceCount}</strong><small>Sources</small></span><span><strong>{site.active.length}</strong><small>Active incidents</small></span></span><span className="heatmap-site-last">Last activity · {ageText(age(site.lastActivity))}</span><span className="heatmap-site-rag"><i />{site.rag.toUpperCase()} · {site.rag === "green" ? "Normal" : site.rag === "amber" ? "Elevated" : "Critical"}</span></button>)}</section>
    <section className="heatmap-panel"><div className="heatmap-section-heading"><div><h2>Source activity matrix</h2><p>Stale sources are marked. Default sort is incidents in the last hour.</p></div><label>Sort by<Select aria-label="Sort matrix by incident count" value={sort} onChange={(e) => setSort(e.target.value as "1h" | "24h")}><option value="1h">Last 1 hour</option><option value="24h">Last 24 hours</option></Select></label></div><div className="heatmap-table-wrap"><table><thead><tr><th scope="col">Site</th><th scope="col">Source</th><th scope="col">Last 1h incidents</th><th scope="col">Last 24h incidents</th><th scope="col">Status</th></tr></thead><tbody>{matrix.map((row) => <tr key={row.source}><td>{row.site}</td><td>{row.source}</td><td>{row.incidents1h}</td><td>{row.incidents24h}</td><td><span className={`heatmap-source-status${row.stale ? " is-stale" : ""}`}><i />{row.status}</span></td></tr>)}</tbody></table></div></section>
    <section className="heatmap-panel"><div className="heatmap-section-heading"><div><h2>Active incident queue{selected ? ` · ${selected}` : ""}</h2><p>{queue.length} active incidents{selected ? " at selected site" : " across sites"}.</p></div><label>Site filter<Select aria-label="Filter incident queue by site" value={selected} onChange={(e) => chooseSite(e.target.value)}><option value="">All sites</option>{siteNames.map((name) => <option key={name}>{name}</option>)}</Select></label></div>{queue.length ? <div className="heatmap-queue">{queue.map((incident) => <Link key={incident.id} to={`/incidents/${encodeURIComponent(incident.id)}`}><span>{incident.site_name}</span><strong>{incident.type}</strong><span>{incident.priority} · {incident.status}</span><small>{incident.id}</small></Link>)}</div> : <p className="heatmap-empty">No active incidents for this site selection.</p>}</section></>}
  </main>;
}
