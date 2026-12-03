import { ArrowLeft, Info } from "lucide-react";
import { Link } from "react-router-dom";
import { DataProvenanceBadge, SecurityStatusBadge } from "@frontend/components/ui";
import type { SecurityStatus } from "@security/data/securityMock";

type Control = { label: string; value: string; definition: string; status: SecurityStatus; href?: string };
const isolation: Control[] = [
  { label: "Model type", value: "Single-instance prototype · multi-tenant planned", definition: "Describes whether a deployment serves one organisation or isolates multiple organisations. Multi-tenant service is not established.", status: "required" },
  { label: "Organisation data isolation", value: "org_id scoping — Planned", definition: "Every query and write must be scoped to the authenticated organisation and checked server-side.", status: "required", href: "/security?section=access-roles" },
  { label: "Evidence isolation", value: "Per-organisation storage namespace — Planned", definition: "Evidence storage must use organisation-scoped namespaces with authorization on every access.", status: "required", href: "/security/encryption" },
];
const checks: Control[] = [
  { label: "Query scoping by organisation and site enforced", value: "Not established in this prototype.", definition: "Database queries and mutations are scoped to the current organisation and the user's authorized sites.", status: "required", href: "/security?section=access-roles" },
  { label: "Cross-organisation access attempts denied", value: "Not verified; no cross-organisation data is shown here.", definition: "Requests attempting to access another organisation's data are denied and audited.", status: "required" },
  { label: "Evidence URL authorization per organisation", value: "Not established for a deployed evidence service.", definition: "Evidence and thumbnail URLs verify authentication, organisation, and site access on every request.", status: "required", href: "/security/encryption" },
];

function Definition({ text }: { text: string }) { return <span className="tenancy-definition" title={text} aria-label={text} tabIndex={0}><Info size={14} aria-hidden="true" /></span>; }
function ControlRow({ item }: { item: Control }) { return <div className="tenancy-row"><div><strong>{item.label}<Definition text={item.definition} /></strong><p>{item.value}</p></div><SecurityStatusBadge status={item.status} />{item.href && <Link className="text-link" to={item.href}>Related control</Link>}</div>; }

export function SecurityTenancyPage() {
  return <main className="security-tenancy-page"><div className="auth-back"><Link to="/security"><ArrowLeft size={15} aria-hidden="true" />Security overview</Link><DataProvenanceBadge kind="Mock" /></div><header className="page-heading"><div><h1>Tenancy &amp; isolation</h1><p>Organisation and site boundaries in the current implementation.</p></div></header><div className="security-honesty" role="note"><p>This prototype does not establish multi-tenant isolation. Do not use it to serve multiple organisations.</p></div><section className="auth-card"><div className="auth-section-heading"><div><h2>Isolation model</h2><p>Planned architecture is labeled as planned and is not presented as an implemented control.</p></div></div><div className="tenancy-list">{isolation.map((item) => <ControlRow key={item.label} item={item} />)}</div></section><section className="tenancy-current"><h2>Current state</h2><p>This prototype runs as a single instance with SQLite. Organisation-level data isolation has not been established.</p><strong>Multi-tenant isolation is Required before serving multiple organisations.</strong></section><section className="auth-card"><div className="auth-section-heading"><div><h2>Boundary checks</h2><p>All checks remain Required until implementation evidence is verified.</p></div></div><div className="tenancy-list">{checks.map((item) => <ControlRow key={item.label} item={item} />)}</div></section><footer className="tenancy-related"><span>Related controls</span><Link to="/security/encryption">Encryption</Link><Link to="/security?section=access-roles">Access &amp; Roles</Link></footer></main>;
}
