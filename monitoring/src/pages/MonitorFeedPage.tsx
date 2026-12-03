import { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, ArrowUp, CheckCircle2, CircleDot, RefreshCw, UserRound, Video } from "lucide-react";
import { Link } from "react-router-dom";
import { Button, DataProvenanceBadge, Skeleton } from "@frontend/components/ui";
import { getMockIncidentStore } from "@frontend/data/incidentsMock";
import { initialMockEvidence } from "@frontend/data/evidenceMock";
import { LiveDot } from "@monitoring/components/MonitoringTrust";

type EventType = "incident.created" | "incident.labeled" | "incident.assigned" | "incident.status_changed" | "job.failed" | "job.completed";
type FeedEvent = { id: string; type: EventType; timestamp: string; summary: string; link: string; severity?: "high" | "medium" | "low" };
type Filter = "all" | "incidents" | "jobs" | "labels";
const typeLabels: Record<EventType, string> = { "incident.created": "Incident created", "incident.labeled": "Labeled", "incident.assigned": "Assigned", "incident.status_changed": "Status changed", "job.failed": "Job failed", "job.completed": "Job completed" };
const timeFmt = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "medium" });
const relative = (iso: string) => { const sec = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000)); return sec < 60 ? `${sec}s ago` : sec < 3600 ? `${Math.floor(sec / 60)}m ago` : `${Math.floor(sec / 3600)}h ago`; };
const icons: Record<EventType, typeof CircleDot> = { "incident.created": CircleDot, "incident.labeled": CheckCircle2, "incident.assigned": UserRound, "incident.status_changed": AlertTriangle, "job.failed": AlertTriangle, "job.completed": Video };
function seedEvents(): FeedEvent[] {
  const incidents = getMockIncidentStore();
  const incidentEvents: FeedEvent[] = incidents.slice(0, 12).flatMap((item, i) => {
    const event: FeedEvent = { id: `feed-created-${item.id}`, type: "incident.created", timestamp: item.created_at, summary: `Incident ${item.id} created — ${item.site_name}, ${item.type}, ${item.priority} priority.`, link: `/incidents/${encodeURIComponent(item.id)}`, severity: item.priority };
    const secondary: EventType | null = item.review_label ? "incident.labeled" : item.owner_name ? "incident.assigned" : null;
    return secondary ? [event, { ...event, id: `feed-${secondary}-${item.id}`, type: secondary, timestamp: new Date(new Date(item.created_at).getTime() + (i + 1) * 60_000).toISOString(), summary: secondary === "incident.labeled" ? `${item.id} received the ${item.review_label} review label.` : `${item.id} assigned to ${item.owner_name}.` }] : [event];
  });
  const jobs: FeedEvent[] = initialMockEvidence.filter((item) => item.status === "failed" || item.status === "ready").map((item) => ({ id: `feed-job-${item.id}`, type: item.status === "failed" ? "job.failed" : "job.completed", timestamp: item.uploaded_at, summary: item.status === "failed" ? `Processing failed for ${item.file_name}.` : `Processing completed for ${item.file_name}.`, link: "/monitor/jobs" }));
  return [...incidentEvents, ...jobs].sort((a, b) => b.timestamp.localeCompare(a.timestamp));
}

function filterEvent(event: FeedEvent, filter: Filter) { if (filter === "all") return true; if (filter === "jobs") return event.type.startsWith("job."); if (filter === "labels") return event.type === "incident.labeled"; return event.type.startsWith("incident.") && event.type !== "incident.labeled"; }

export function MonitorFeedPage() {
  const [events, setEvents] = useState<FeedEvent[]>([]); const [filter, setFilter] = useState<Filter>("all"); const [connecting, setConnecting] = useState(true); const [disconnected, setDisconnected] = useState(false); const [paused, setPaused] = useState(false); const [unseen, setUnseen] = useState(0); const [away, setAway] = useState(0); const [loading, setLoading] = useState(true); const [generation, setGeneration] = useState(0);
  const feedRef = useRef<HTMLDivElement>(null); const atTopRef = useRef(true); const hiddenAtRef = useRef<number | null>(null); const tickRef = useRef(0);
  useEffect(() => { const timer = window.setTimeout(() => { setEvents(seedEvents()); setLoading(false); setConnecting(false); }, 350); return () => window.clearTimeout(timer); }, [generation]);
  useEffect(() => {
    if (connecting || disconnected) return;
    const poll = window.setInterval(() => {
      tickRef.current += 1;
      if (tickRef.current % 3 !== 0) return;
      const fixtures = seedEvents();
      const candidate = fixtures[tickRef.current % Math.max(fixtures.length, 1)];
      if (!candidate) return;
      const event = { ...candidate, id: `${candidate.id}-poll-${tickRef.current}`, timestamp: new Date().toISOString() };
      setEvents((items) => [event, ...items].slice(0, 80));
      if (!atTopRef.current || paused) setUnseen((count) => count + 1);
    }, 5000);
    return () => window.clearInterval(poll);
  }, [connecting, disconnected, paused]);
  useEffect(() => {
    const visibility = () => {
      if (document.hidden) { hiddenAtRef.current = Date.now(); return; }
      if (hiddenAtRef.current !== null) { const elapsed = Date.now() - hiddenAtRef.current; if (elapsed > 5 * 60_000) { const count = Math.floor(elapsed / 15_000); setAway(count); setUnseen((n) => n + count); } hiddenAtRef.current = null; }
    };
    document.addEventListener("visibilitychange", visibility); return () => document.removeEventListener("visibilitychange", visibility);
  }, []);
  const visible = useMemo(() => events.filter((event) => filterEvent(event, filter)), [events, filter]);
  const newIds = new Set(visible.slice(0, unseen).map((event) => event.id));
  const earlier = visible.filter((event) => !newIds.has(event.id));
  const jumpToNew = () => { setUnseen(0); setAway(0); atTopRef.current = true; setPaused(false); feedRef.current?.scrollTo({ top: 0, behavior: "smooth" }); };
  const reconnect = () => { setDisconnected(false); setConnecting(true); setLoading(true); setGeneration((n) => n + 1); };
  const tabs: { id: Filter; label: string }[] = [{ id: "all", label: "All" }, { id: "incidents", label: "Incidents" }, { id: "jobs", label: "Jobs" }, { id: "labels", label: "Labels" }];
  return <main className="monitor-feed-page"><header className="feed-header"><div><div className="monitor-title-row"><h1>Incident Queue Live Feed</h1><DataProvenanceBadge kind="Mock" /></div><p>Chronological incident and processing activity.</p></div><div className="feed-connection"><LiveDot status={disconnected ? "disconnected" : connecting ? "reconnecting" : "polling"} /><Button size="sm" variant="ghost" onClick={() => setPaused((value) => !value)}>{paused ? "Resume updates" : "Pause updates"}</Button>{disconnected ? <Button size="sm" variant="secondary" onClick={reconnect}><RefreshCw size={14} />Reconnect</Button> : <span className="feed-poll-note">5s fallback · SSE unavailable</span>}</div></header>
    <div className="feed-boundary">Prototype activity feed. New entries are simulated from mock records; no live event connection is available.</div>
    {disconnected && <div className="feed-disconnected-banner" role="alert">Feed disconnected. Reconnect to resume polling.</div>}{away > 0 && <div className="feed-away-banner" role="status">You were away. {away} events occurred.</div>}
    <div className="feed-filter-chips" role="group" aria-label="Filter feed events">{tabs.map((tab) => <button key={tab.id} type="button" className={filter === tab.id ? "is-active" : ""} aria-pressed={filter === tab.id} onClick={() => setFilter(tab.id)}>{tab.label}</button>)}</div>
    <div className="feed-stream-wrap" onScroll={(e) => { const top = e.currentTarget.scrollTop <= 3; atTopRef.current = top; setPaused(!top); }} ref={feedRef}>
      {unseen > 0 && <button className="feed-new-events-pill" onClick={jumpToNew}><ArrowUp size={14} />{unseen} new events</button>}
      <div className="feed-stream" aria-live="polite" aria-relevant="additions">{loading ? Array.from({ length: 3 }, (_, index) => <article className="feed-event-skeleton" key={index}><Skeleton width="65px" /><Skeleton width="100%" height="20px" /><Skeleton width="80%" /></article>) : visible.length === 0 ? <div className="feed-empty">Waiting for activity. Events will appear here.</div> : <>
        {unseen > 0 && visible.slice(0, unseen).length > 0 && <div className="feed-separator"><span>New</span></div>}
        {visible.slice(0, unseen).map((event) => <FeedCard event={event} key={event.id} isNew />)}
        {earlier.length > 0 && <div className="feed-separator"><span>Earlier</span></div>}
        {earlier.map((event) => <FeedCard event={event} key={event.id} />)}
      </>}</div>
    </div>
  </main>;
}

function FeedCard({ event, isNew = false }: { event: FeedEvent; isNew?: boolean }) {
  const Icon = icons[event.type];
  return <article className={`feed-event-card${isNew ? " is-new" : ""}`}><time className="feed-event-time" dateTime={event.timestamp} title={timeFmt.format(new Date(event.timestamp))}>{relative(event.timestamp)}</time><div className="feed-event-content"><div className="feed-event-type"><Icon size={15} aria-hidden="true" /><span>{typeLabels[event.type]}</span>{event.severity && <span className={`feed-severity feed-severity--${event.severity}`}><i />{event.severity} priority</span>}</div><p>{event.summary}</p></div><Link className="feed-open-link" to={event.link}>Open</Link></article>;
}
