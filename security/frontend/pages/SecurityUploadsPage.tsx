import { useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { ArrowLeft, Info, Upload } from "lucide-react";
import { Link } from "react-router-dom";
import { Button, DataProvenanceBadge, Field, Input, SecurityStatusBadge } from "@frontend/components/ui";
import type { SecurityStatus } from "@security/data/securityMock";

const allowed = ["mp4", "mov", "webm"];
const maxBytes = 250 * 1024 * 1024;
const formatBytes = (bytes: number) => bytes < 1024 * 1024 ? `${Math.round(bytes / 1024)} KB` : `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
type Check = { label: string; value: string; status: SecurityStatus; definition: string };
const rules: Check[] = [
  { label: "Filename policy", value: "Generated filenames are used by the evidence mock; disk behavior requires backend verification.", status: "in-progress", definition: "The application generates storage names and does not use a user-supplied filename as a disk path." },
  { label: "File type / content check", value: "Allowed extension and MIME type are checked in the upload UI; server-side inspection is unverified.", status: "in-progress", definition: "Extension and declared MIME type are checked before upload. Content inspection by the server has not been verified." },
  { label: "Safe storage path", value: "Storage path safety is not verified for a deployed backend.", status: "unknown", definition: "Files are stored outside user-controlled paths with appropriate access restrictions." },
];
const storage: Check[] = [
  { label: "Media separated from relational metadata", value: "Storage architecture not verified.", status: "unknown", definition: "Media files and relational metadata use appropriately separated storage systems." },
  { label: "Private evidence access", value: "Authentication on every clip and thumbnail request is not verified.", status: "required", definition: "Every evidence and thumbnail request requires authentication and authorization." },
];

function StatusLine({ item }: { item: Check }) { return <div className="upload-status-row"><div><strong>{item.label}<span className="upload-info" tabIndex={0} title={item.definition} aria-label={item.definition}><Info size={14} /></span></strong><p>{item.value}</p></div><SecurityStatusBadge status={item.status} /></div>; }

export function SecurityUploadsPage() {
  const [maxSize, setMaxSize] = useState("250");
  const [savedMax, setSavedMax] = useState("250");
  const [audit, setAudit] = useState<{ time: string; message: string }[]>([]);
  const [result, setResult] = useState<{ passed: boolean; message: string; name: string } | null>(null);
  const [notice, setNotice] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const log = (message: string) => setAudit((entries) => [{ time: new Date().toISOString(), message }, ...entries]);
  const saveLimit = (event: FormEvent) => { event.preventDefault(); setSavedMax(maxSize); log(`Upload size limit changed to ${maxSize} MB (prototype setting).`); setNotice("Limit saved for this prototype session. Backend enforcement is not confirmed."); };
  const validate = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.currentTarget.files?.[0];
    if (!file) return;
    const ext = file.name.split(".").pop()?.toLowerCase() || "";
    let message = "Accepted file extension, MIME type, and size.";
    let passed = true;
    if (!allowed.includes(ext)) { passed = false; message = `File extension .${ext || "(none)"} is not allowed. Allowed types: ${allowed.join(", ")}.`; }
    else if (!(["video/mp4", "video/quicktime", "video/webm"].includes(file.type))) { passed = false; message = `Declared MIME type ${file.type || "(missing)"} does not match an allowed video type.`; }
    else if (file.size > Number(savedMax) * 1024 * 1024) { passed = false; message = `File is ${formatBytes(file.size)}; the current UI limit is ${savedMax} MB.`; }
    setResult({ passed, message, name: file.name });
    log(`Test validation ${passed ? "passed" : "rejected"}: ${file.name} · ${message}`);
    // Do not read, upload, or persist the selected file. Clear the browser selection after checking metadata.
    event.currentTarget.value = "";
  };
  return <main className="security-uploads-page"><div className="auth-back"><Link to="/security"><ArrowLeft size={15} aria-hidden="true" />Security overview</Link><DataProvenanceBadge kind="Mock" /></div><header className="page-heading"><div><h1>Upload validation &amp; safe storage</h1><p>Evidence upload rules and current implementation evidence.</p></div></header><div className="footage-boundary" role="note">Upload limits and validation are documented; confirm enforcement matches this screen before relying on them.</div>
    <section className="auth-card"><div className="auth-section-heading"><div><h2>Validation rules</h2><p>Current upload UI checks; production backend enforcement needs independent verification.</p></div></div><div className="upload-types"><strong>Allowed file types</strong><div>{allowed.map((type) => <span key={type}>.{type}</span>)}</div></div><form className="upload-limit-form" onSubmit={saveLimit}><Field id="upload-max-size" label="Maximum size (MB)" hint="Evidence upload currently uses a 250 MB client-side limit. A saved value here is a prototype preference only."><Input id="upload-max-size" type="number" min="1" max="250" value={maxSize} onChange={(e) => setMaxSize(e.target.value)} /></Field><strong className="upload-current-limit">Current evidence UI limit: {savedMax} MB</strong><Button variant="primary" type="submit">Save limit</Button></form><div className="upload-status-list">{rules.map((item) => <StatusLine key={item.label} item={item} />)}</div></section>
    <section className="auth-card"><div className="auth-section-heading"><div><h2>Storage</h2><p>Storage implementation details are not exposed.</p></div></div><div className="upload-status-list">{storage.map((item) => <StatusLine key={item.label} item={item} />)}</div><Link className="text-link" to="/security/encryption">Review encryption and at-rest posture</Link></section>
    <section className="auth-card upload-test-card"><div className="auth-section-heading"><div><h2>Test validation</h2><p><span className="upload-test-tag">Test only</span> Checks file metadata in this browser; the sample is not uploaded, read, or stored.</p></div></div><input ref={inputRef} className="sr-only" type="file" accept=".mp4,.mov,.webm,video/mp4,video/quicktime,video/webm" onChange={validate} aria-label="Choose sample video for validation test" /><Button variant="secondary" onClick={() => inputRef.current?.click()}><Upload size={15} />Choose sample file</Button>{result && <div className={`upload-test-result ${result.passed ? "is-pass" : "is-reject"}`} role="status"><strong>{result.passed ? "Pass" : "Reject"}: {result.name}</strong><span>{result.message}</span></div>}</section>
    {notice && <p className="footage-notice" role="status" aria-live="polite">{notice}</p>}{audit.length > 0 && <section className="auth-card"><h2>Change audit</h2><ul className="auth-audit-list">{audit.map((item, index) => <li key={`${item.time}-${index}`}><time dateTime={item.time}>{new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" }).format(new Date(item.time))}</time><span>{item.message}</span></li>)}</ul></section>}
  </main>;
}
