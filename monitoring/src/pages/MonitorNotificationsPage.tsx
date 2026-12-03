import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Button, DataProvenanceBadge, EmptyState, Modal } from "@frontend/components/ui";
import { appendSecurityAuditRecord } from "@security/data/securityAuditMock";

type Channel = { key: string; name: string; status: "active" | "degraded" | "not-configured"; lastSent: string | null; rate: number | null };
type Delivery = { id: string; timestamp: string; incidentId: string; channel: string; recipient: string; status: "delivered" | "failed" | "queued" | "not-configured"; error: string; payload: string };
const channels: Channel[] = [
  { key: "inapp", name: "In-app", status: "not-configured", lastSent: null, rate: null },
  { key: "email", name: "Email", status: "not-configured", lastSent: null, rate: null },
  { key: "sms", name: "SMS", status: "not-configured", lastSent: null, rate: null },
  { key: "webhook", name: "Webhook / Slack", status: "not-configured", lastSent: null, rate: null },
];
const mockDeliveries: Delivery[] = [];
const channelName: Record<string, string> = { inapp: "In-app", email: "Email", sms: "SMS", webhook: "Webhook / Slack" };
const statusName: Record<Delivery["status"], string> = { delivered: "Delivered", failed: "Failed", queued: "Queued", "not-configured": "Not configured" };
const dateFmt = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" });

function maskedRecipient(recipient: string) {
  if (recipient.includes("@")) { const [user, domain] = recipient.split("@"); return `${"•".repeat(Math.max(0, user.length - 4))}${user.slice(-4)}@${domain}`; }
  return `${"•".repeat(Math.max(0, recipient.length - 4))}${recipient.slice(-4)}`;
}

export function MonitorNotificationsPage() {
  const [from, setFrom] = useState(""); const [to, setTo] = useState(""); const [deliveries, setDeliveries] = useState(mockDeliveries); const [selected, setSelected] = useState<Delivery | null>(null); const [notice, setNotice] = useState("");
  const filtered = useMemo(() => deliveries.filter((item) => (!from || item.timestamp >= new Date(`${from}T00:00:00`).toISOString()) && (!to || item.timestamp <= new Date(`${to}T23:59:59.999`).toISOString())).sort((a, b) => b.timestamp.localeCompare(a.timestamp)), [deliveries, from, to]);
  const allUnconfigured = channels.every((channel) => channel.status === "not-configured");
  const failed = filtered.filter((item) => item.status === "failed");
  const retry = (item: Delivery) => {
    if (item.status !== "failed" || channels.find((channel) => channel.key === item.channel)?.status !== "active") return;
    const timestamp = new Date().toISOString();
    setDeliveries((items) => items.map((entry) => entry.id === item.id ? { ...entry, status: "queued", timestamp } : entry));
    appendSecurityAuditRecord({ timestamp, user: "Alex Morgan", role: "Admin", action: "notification_retry", object_type: "incident", object_id: item.incidentId, site: "All sites", details: `Retried notification delivery ${item.id}. Recipient remains masked.`, object_exists: true });
    setNotice(`Retry queued for ${item.incidentId}; action added to the audit log.`); setSelected(null);
  };
  return <main className="monitor-notifications-page"><header className="monitor-source-heading"><div><div className="monitor-title-row"><h1>Notification delivery</h1><DataProvenanceBadge kind="Mock" /></div><p>Delivery status and escalation visibility.</p></div><Link className="text-link" to="/monitor">Live Operations</Link></header>
    <div className="notification-boundary" role="note">Notification delivery is partially implemented. Channels marked “Not configured” will not send. Do not rely on AlertEye for life-safety notification until all required channels are verified.</div>
    {allUnconfigured && <div className="notification-no-channels" role="status">No notification channels configured. Alerts visible only in-app.</div>}
    <section className="notification-panel"><div className="notification-heading"><div><h2>Channels</h2><p>Success rate is shown only when delivery confirmations are available.</p></div></div><div className="notification-channel-grid">{channels.map((channel) => <article key={channel.key}><strong>{channel.name}</strong><span className={`notification-channel-status notification-channel-status--${channel.status}`}><i />{channel.status === "not-configured" ? "Not configured" : channel.status === "active" ? "Active" : "Degraded"}</span><small>Last sent: {channel.lastSent ? dateFmt.format(new Date(channel.lastSent)) : "—"}</small><small>Success rate (24h): {channel.rate === null ? "—" : `${Math.round(channel.rate * 100)}%`}</small></article>)}</div></section>
    <section className="notification-panel"><div className="notification-heading"><div><h2>Delivery log</h2><p>Recipients are masked. Payload previews omit secrets and full personal details.</p></div>{failed.length > 0 && <Button variant="danger" onClick={() => setSelected(failed[0])}>Review failed ({failed.length})</Button>}</div><div className="notification-filters"><label>From<input aria-label="Start date" type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></label><label>To<input aria-label="End date" type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label></div>{filtered.length ? <div className="notification-table-wrap"><table><thead><tr><th scope="col">Time</th><th scope="col">Incident</th><th scope="col">Channel</th><th scope="col">Recipient</th><th scope="col">Status</th><th scope="col">Error</th></tr></thead><tbody>{filtered.map((item) => <tr key={item.id} tabIndex={0} onClick={() => setSelected(item)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setSelected(item); } }}><td><time dateTime={item.timestamp}>{dateFmt.format(new Date(item.timestamp))}</time></td><td><Link to={`/incidents/${encodeURIComponent(item.incidentId)}`} onClick={(e) => e.stopPropagation()}>{item.incidentId}</Link></td><td>{channelName[item.channel]}</td><td>{maskedRecipient(item.recipient)}</td><td><span className={`notification-delivery-status notification-delivery-status--${item.status}`}>{statusName[item.status]}</span></td><td>{item.error || "—"}</td></tr>)}</tbody></table></div> : <EmptyState title="No notifications sent in this period" description="No delivery records are available. Unconfigured channels will not send." />}</section>
    <section className="notification-panel"><div className="notification-heading"><div><h2>Escalation rules</h2><p>Prototype summary; delivery channels are not configured.</p></div><Link className="text-link" to="/rules">Review Rules</Link></div><div className="notification-escalation"><span>Escalation priorities</span><strong>High, Critical · Planned</strong></div><div className="notification-escalation"><span>On-call per shift</span><strong>Arun K. · Prototype roster</strong><Link to="/monitor/handover">Shift handover</Link></div></section>
    {notice && <p className="notification-notice" role="status" aria-live="polite">{notice}</p>}
    <Modal open={Boolean(selected)} title="Delivery details" onClose={() => setSelected(null)} footer={<>{selected?.status === "failed" && channels.find((c) => c.key === selected.channel)?.status === "active" && <Button variant="primary" onClick={() => selected && retry(selected)}>Retry delivery</Button>}<Button variant="secondary" onClick={() => setSelected(null)}>Close</Button></>}>{selected && <div className="notification-detail"><p>Payload preview (sanitized)</p><pre>{selected.payload.replace(/(password|token|secret|email|phone)\s*[:=]\s*[^,}\s]+/gi, "$1: [redacted]")}</pre><dl><div><dt>Status</dt><dd>{statusName[selected.status]}</dd></div><div><dt>Error</dt><dd>{selected.error || "None"}</dd></div><div><dt>Recipient</dt><dd>{maskedRecipient(selected.recipient)}</dd></div></dl></div>}</Modal>
  </main>;
}
