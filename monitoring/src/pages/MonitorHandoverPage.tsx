import { useMemo, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { Button, DataProvenanceBadge, Textarea } from "@frontend/components/ui";
import { getMockIncidentStore } from "@frontend/data/incidentsMock";
import { initialMockEvidence } from "@frontend/data/evidenceMock";
import { initialSites, initialSources } from "@frontend/data/sourcesMock";
import { appendSecurityAuditRecord } from "@security/data/securityAuditMock";
import { RAGStatusBanner } from "@monitoring/components/MonitoringTrust";

type HandoverNote = { id: string; author: string; timestamp: string; text: string };
const storageKey = "cybersoul.monitor.handover.notes";
const localDateKey = (() => { const today = new Date(); return `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`; })();
const ackKey = `cybersoul.monitor.handover.ack.${localDateKey}-1400`;
const fmt = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" });
const activeStatuses = ["new", "assigned", "acknowledged", "investigating", "escalated"];
function readNotes(): HandoverNote[] { try { return JSON.parse(localStorage.getItem(storageKey) || "[]") as HandoverNote[]; } catch { return []; } }

export function MonitorHandoverPage() {
  const [notes, setNotes] = useState<HandoverNote[]>(readNotes);
  const [draft, setDraft] = useState(""); const [confirmedReview, setConfirmedReview] = useState(false); const [acknowledged, setAcknowledged] = useState(() => localStorage.getItem(ackKey) === "true"); const [notice, setNotice] = useState("");
  const incidents = getMockIncidentStore();
  const active = incidents.filter((item) => activeStatuses.includes(item.status));
  const awaiting = active.filter((item) => item.review_label === null);
  const unassigned = active.filter((item) => !item.owner_name);
  const escalated = incidents.filter((item) => item.status === "escalated");
  const failedJobs = initialMockEvidence.filter((item) => item.status === "failed");
  const sourceHealth = initialSources.map((source) => ({ source, site: initialSites.find((s) => s.id === source.site_id)?.name || "Unknown", state: source.status === "supported" && source.test_record?.passed ? "Active" : source.status === "testing" ? "Stale" : source.status === "unsupported" ? "Offline" : "Not configured" })).filter(({ state }) => state === "Offline" || state === "Stale");
  const currentNotes = useMemo(() => notes.filter((note) => new Date(note.timestamp).getTime() >= new Date(`${localDateKey}T00:00:00`).getTime()), [notes]);
  const previousNotes = useMemo(() => notes.filter((note) => !currentNotes.includes(note)), [notes, currentNotes]);
  const itemLink = (id: string) => <Link className="handover-id" to={`/incidents/${encodeURIComponent(id)}`}>{id}</Link>;
  const saveNote = (event: FormEvent) => {
    event.preventDefault(); const text = draft.trim(); if (!text) return;
    const timestamp = new Date().toISOString(); const entry = { id: `NOTE-${Date.now()}`, author: "Alex Morgan", timestamp, text };
    const updated = [entry, ...notes]; setNotes(updated); localStorage.setItem(storageKey, JSON.stringify(updated));
    appendSecurityAuditRecord({ timestamp, user: entry.author, role: "Manager", action: "handover_note", object_type: "policy", object_id: "SHIFT-14-22", site: "All sites", details: `Saved handover note: ${text}`, object_exists: true });
    setDraft(""); setNotice("Note saved and added to the audit log.");
  };
  const acknowledge = () => {
    if (!confirmedReview || acknowledged) return;
    const timestamp = new Date().toISOString(); localStorage.setItem(ackKey, "true"); setAcknowledged(true);
    appendSecurityAuditRecord({ timestamp, user: "Arun K.", role: "Operator", action: "handover_acknowledged", object_type: "policy", object_id: "SHIFT-14-22", site: "All sites", details: `Shift handover acknowledged by Arun K. at ${fmt.format(new Date(timestamp))}.`, object_exists: true });
    setNotice(`Handover acknowledged by Arun K. at ${fmt.format(new Date(timestamp))}. This acknowledgement cannot be undone.`);
  };
  const rag: "red" | "amber" | "green" = escalated.some((item) => item.priority === "high") ? "red" : active.length || failedJobs.length || sourceHealth.length ? "amber" : "green";
  return <main className="monitor-handover-page"><header className="monitor-source-heading"><div><div className="monitor-title-row"><h1>Shift handover</h1><DataProvenanceBadge kind="Mock" /></div><p>Shift window 14:00–22:00 · Outgoing: Priya M. · Incoming: Arun K.</p></div><Link className="text-link" to="/monitor">Live Operations</Link></header><RAGStatusBanner status={rag} text={`${awaiting.length} awaiting verification · ${unassigned.length} unassigned · ${escalated.length} escalated · ${failedJobs.length} failed jobs · ${sourceHealth.length} stale/offline sources.`} />
    <section className="handover-summary"><div className="handover-summary-heading"><div><h2>Open items summary</h2><p>Computed current-state briefing. Review details in the operational screens.</p></div><span>Read only</span></div>{active.length === 0 && failedJobs.length === 0 && sourceHealth.length === 0 ? <p className="handover-clear">No open items. Queue is clear.</p> : <div className="handover-item-grid"><article><strong>Awaiting verification <span>{awaiting.length}</span></strong><div>{awaiting.length ? awaiting.slice(0, 5).map((item) => <span key={item.id}>{itemLink(item.id)}</span>) : <small>None</small>}</div></article><article><strong>Unassigned incidents <span>{unassigned.length}</span></strong><div>{unassigned.length ? unassigned.map((item) => <span key={item.id}>{itemLink(item.id)}</span>) : <small>None</small>}</div></article><article><strong>Escalated incidents <span>{escalated.length}</span></strong><div>{escalated.length ? escalated.map((item) => <span key={item.id}>{itemLink(item.id)}</span>) : <small>None</small>}</div></article><article><strong>Failed jobs <span>{failedJobs.length}</span></strong><div>{failedJobs.length ? failedJobs.map((job) => <Link className="handover-id" key={job.id} to="/monitor/jobs">{job.id}</Link>) : <small>None</small>}</div></article><article><strong>Offline / stale sources <span>{sourceHealth.length}</span></strong><div>{sourceHealth.length ? sourceHealth.map(({ source, state }) => <Link className="handover-source-link" key={source.id} to="/monitor/sources">{source.label} · {state}</Link>) : <small>None</small>}</div></article></div>}</section>
    <section className="handover-notes-panel"><div><h2>Notes for the next shift</h2><p>Plain text only. Notes are stored in this browser prototype and appear in the audit log.</p></div><form onSubmit={saveNote}><label htmlFor="handover-note">Anything the next shift should know? Ongoing activity, expected events, system issues.</label><Textarea id="handover-note" rows={4} value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Anything the next shift should know? Ongoing activity, expected events, system issues." /><Button variant="primary" type="submit" disabled={!draft.trim()}>Save note</Button></form><details className="handover-previous-notes"><summary>Previous shift’s notes ({previousNotes.length})</summary>{previousNotes.length ? <ul>{previousNotes.map((note) => <li key={note.id}><div><strong>{note.author}</strong><time dateTime={note.timestamp}>{fmt.format(new Date(note.timestamp))}</time></div><p>{note.text}</p></li>)}</ul> : <p>No notes from previous shift.</p>}</details>{currentNotes.length > 0 && <div className="handover-current-notes"><h3>Notes saved this shift</h3>{currentNotes.map((note) => <article key={note.id}><strong>{note.author}</strong><time dateTime={note.timestamp}>{fmt.format(new Date(note.timestamp))}</time><p>{note.text}</p></article>)}</div>}</section>
    <section className="handover-ack-panel"><div><h2>Acknowledge handover</h2><p>Confirm after reviewing the summary and notes. Acknowledgement is recorded in the append-only audit log and cannot be undone.</p></div><label className="handover-confirm-check"><input type="checkbox" checked={confirmedReview} onChange={(e) => setConfirmedReview(e.target.checked)} disabled={acknowledged} /><span>I’ve reviewed the open items and shift notes.</span></label><Button variant="primary" onClick={acknowledge} disabled={!confirmedReview || acknowledged}>{acknowledged ? "Handover acknowledged" : "Acknowledge handover"}</Button></section>
    {notice && <p className="handover-notice" role="status" aria-live="polite">{notice}</p>}
    <nav className="handover-quick-links" aria-label="Quick links"><span>Quick links</span><Link to="/monitor">Dashboard</Link><Link to="/incidents">Incident Queue</Link><Link to="/monitor/sources">Source Health</Link></nav>
  </main>;
}
