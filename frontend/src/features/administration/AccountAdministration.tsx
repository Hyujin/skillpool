import { Status } from "../../components/Status";
import { ActionDialog, DialogActions, DialogTrigger } from "../../components/ActionDialog";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { API_BASE_URL, authFetch } from "../../api/authFetch";
import WorkspaceShell from "../../components/WorkspaceShell";
import { AccountHandoffReview } from "../hr/Onboarding";
import type { Employee } from "../../App";
import "./AccountAdministration.css";

type Role = "employee" | "manager" | "admin" | "hr";
type Account = { id: number; email: string; full_name: string; role: string; is_active: boolean; pending_activation: boolean };
type Activation = { id: number; email: string; activation_token: string };
type Row = { row: number; email: string; status: string; message: string; full_name?: string; role?: Role };
type Counts = { valid: number; invalid: number; conflict: number };
type Preview = { rows: Row[]; counts: Counts; confirmation: string };
type ImportResult = { rows: Row[]; created: number; skipped: number; activations: Activation[] };
type Page = { accounts: Account[]; page: number; total: number; synthetic_enabled: boolean; employment_access_available?: boolean };
type EmploymentAccess = {
  category: string; episode_id: number | null; employment_version: number | null; eligibility: string;
  code: string; reactivation_required: boolean; account_active: boolean; pending_activation: boolean;
};
const base = "/administration/accounts";
const tabs = [
  { id: "accounts", label: "Accounts" },
  { id: "create-account", label: "Create account" },
  { id: "bulk-accounts", label: "Bulk import" },
  { id: "account-handoffs", label: "Account handoffs" },
] as const;
type Tab = typeof tabs[number]["id"];

function AccountPagination({ page, pageCount, change }: {
  page: number; pageCount: number; change: (page: number) => void;
}) {
  const pages = pageCount <= 7 ? Array.from({ length: pageCount }, (_, index) => index + 1)
    : [...new Set([1, Math.min(Math.max(2, page - 1), pageCount - 3), Math.max(3, Math.min(page, pageCount - 2)),
      Math.max(4, Math.min(page + 1, pageCount - 1)), pageCount])];
  return <nav className="account-actions account-pagination" aria-label="Account pages">
    <button type="button" disabled={page <= 1} onClick={() => change(page - 1)}>Previous</button>
    {pages.map((number, index) => <span key={number}>
      {index > 0 && number - pages[index - 1] > 1 && <span className="account-page-gap" aria-hidden="true">…</span>}
      <button type="button" aria-label={`Page ${number}`} aria-current={number === page ? "page" : undefined}
        onClick={() => change(number)}>{number}</button>
    </span>)}
    <button type="button" disabled={page >= pageCount} onClick={() => change(page + 1)}>Next</button>
  </nav>;
}

function getError(error: unknown) {
  return error instanceof Error ? error.message : "Account request failed.";
}

async function check(response: Response) {
  if (response.ok) return response;
  const detail = (await response.json().catch(() => null))?.detail;
  throw new Error(typeof detail === "string" ? detail : Array.isArray(detail)
    ? detail.map(issue => issue.msg).join(" ") : detail?.message ?? "Account request failed.");
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  return (await check(await authFetch(base + path, options))).json();
}

function EmploymentAccessPanel({ account, ownId, close, onSaved }: {
  account: Account; ownId: number; close: () => void; onSaved: () => void;
}) {
  const [detail, setDetail] = useState<EmploymentAccess>();
  const [reason, setReason] = useState("");
  const [restore, setRestore] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    void request<EmploymentAccess>(`/${account.id}/employment-access`, {signal: controller.signal})
      .then(value => { if (!controller.signal.aborted) setDetail(value); })
      .catch(failure => { if (!controller.signal.aborted) setError(getError(failure)); });
    return () => controller.abort();
  }, [account.id,revision]);
  const rehire = detail?.reactivation_required && detail.episode_id != null;
  const technical = detail?.category === "unclassified";
  const canAuthorize = account.id !== ownId && (technical || (rehire && !detail.pending_activation));
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!detail || !canAuthorize || busy || !reason.trim()) return;
    if (!window.confirm(rehire
      ? `Authorize access for employment episode #${detail.episode_id}?`
      : "Confirm this account is exclusively technical and has no workforce employment history?")) return;
    setBusy(true);
    setError("");
    try {
      const updated = await request<EmploymentAccess>(`/${account.id}/${rehire ? "reactivation" : "technical-authorization"}`, {
        method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({confirm:true,reason:reason.trim(), ...(rehire ? {
          episode_id:detail.episode_id,employment_version:detail.employment_version,restore_account_activity:restore,
        } : {})}),
      });
      setDetail(updated);
      setReason("");
      onSaved();
    } catch (failure) {
      setError(getError(failure));
    } finally { setBusy(false); }
  }
  const labels: Record<string,string> = {ELIGIBLE:"Eligible",ACCOUNT_INACTIVE:"Account disabled",
    EMPLOYMENT_INELIGIBLE:"Employment ineligible",REACTIVATION_REQUIRED:"Reactivation required",
    ACCOUNT_CLASSIFICATION_REQUIRED:"Classification review required"};
  return <ActionDialog title="Review employment access" context={account.full_name} busy={busy} onClose={close}
    description="Review account and employment eligibility. Authorization applies to the displayed account and episode.">
    {error && <p role="alert">{error}</p>}
    {!detail && !error && <p role="status">Loading employment access…</p>}
    {detail && <>
      <p>Account category: {detail.category}</p>
      <p>Administrative account: <Status tone={detail.account_active ? "success" : "neutral"}>{detail.account_active ? "Active" : "Disabled"}</Status></p>
      <p>Employment eligibility: <Status state={detail.eligibility}>{labels[detail.eligibility] ?? detail.eligibility}</Status></p>
      <p><Status state={detail.code}>Application access: {labels[detail.code] ?? detail.code}</Status></p>
      {rehire && <p>HR records the new employment episode. Review it here and independently authorize reactivation before access resumes.</p>}
      {detail.code === "EMPLOYMENT_INELIGIBLE" && <p>HR must review employment dates and eligibility. Account activation alone cannot grant application access.</p>}
      {detail.episode_id != null && <p>Current episode #{detail.episode_id}</p>}
      {canAuthorize && <form onSubmit={submit}>
        {technical && <p>Review the account's purpose and employment history before authorizing exclusive technical use.</p>}
        {rehire && !detail.account_active && <label><input type="checkbox" checked={restore}
          onChange={event => setRestore(event.target.checked)} /> Explicitly restore administrative account activity</label>}
        <label>Authorization reason<textarea required maxLength={500} value={reason}
          onChange={event => setReason(event.target.value)} /></label>
        <DialogActions busy={busy}><button disabled={busy || !reason.trim() || Boolean(rehire && !detail.account_active && !restore)}>
          {rehire ? "Authorize episode reactivation" : "Authorize technical account"}</button></DialogActions>
      </form>}
    </>}
    <button type="button" disabled={busy} onClick={() => { setDetail(undefined); setError(""); setRevision(value=>value+1); }}>Refresh access</button>
    {!canAuthorize && <DialogActions busy={busy}><button type="button" onClick={close}>Close access review</button></DialogActions>}
  </ActionDialog>;
}

function saveFile(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function saveCsv(rows: (string | number)[][], filename: string) {
  const csv = rows.map(row => row.map(value => {
    const cell = String(value);
    const safe = /^[\s]*[=+\-@]|^[\t\r\n]/.test(cell) ? "'" + cell : cell;
    return '"' + safe.replaceAll('"', '""') + '"';
  }).join(",")).join("\r\n");
  saveFile(new Blob([csv], { type: "text/csv;charset=utf-8" }), filename);
}

function downloadActivations(activations: Activation[]) {
  saveCsv([["email", "activation_code"], ...activations.map(entry => [entry.email, entry.activation_token])],
    "skillpool-private-activation-codes.csv");
}

function ImportRows({ rows }: { rows: Row[] }) {
  const [page, setPage] = useState(0);
  return <>
    <div className="account-table" role="region" aria-label="Account directory results" tabIndex={0}><table>
      <caption>Import rows</caption>
      <thead><tr><th scope="col">Row</th><th scope="col">Name or email</th><th scope="col">Role</th><th scope="col">Result</th></tr></thead>
      <tbody>{rows.slice(page * 25, (page + 1) * 25).map((row, index) => (
        <tr key={`${row.row}:${index}`}><td>{row.row}</td><td>{row.full_name ? `${row.full_name} · ${row.email}` : row.email}</td>
          <td>{row.role}</td><td><Status state={row.status}>{row.status}</Status>{row.message && ` · ${row.message}`}</td></tr>
      ))}</tbody>
    </table></div>
    <div className="account-actions">
      <button type="button" disabled={!page} onClick={() => setPage(value => value - 1)}>Previous rows</button>
      <button type="button" disabled={(page + 1) * 25 >= rows.length} onClick={() => setPage(value => value + 1)}>Next rows</button>
    </div>
  </>;
}

export default function AccountAdministration({ employee, onLogout }: { employee: Employee; onLogout: () => void }) {
  const [accessAccount,setAccessAccount] = useState<Account>();
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState("");
  const [tab, setTab] = useState<Tab>("accounts");
  const [page, setPage] = useState(1);
  const [limit, setLimit] = useState(10);
  const [listing, setListing] = useState<{ key: string; data?: Page; error?: string }>();
  const [syntheticEnabled, setSyntheticEnabled] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [role, setRole] = useState<Role>("employee");
  const [issued, setIssued] = useState<{ tab: Tab; activation: Activation }>();
  const [showCode, setShowCode] = useState(false);
  const [file, setFile] = useState<File>();
  const [preview, setPreview] = useState<Preview>();
  const [imported, setImported] = useState<ImportResult>();
  const [count, setCount] = useState("100");
  const [busy, setBusy] = useState(false);
  const [feedbackTab, setFeedbackTab] = useState<Tab>("accounts");
  const [notice, setNotice] = useState("");
  const [failure, setFailure] = useState("");
  const query = `?q=${encodeURIComponent(filter)}&page=${page}&limit=${limit}`;
  const listKey = `${query}:${refresh}`;
  const result = listing?.key === listKey ? listing.data : undefined;
  const listError = listing?.key === listKey ? listing.error : undefined;
  const pageCount = result ? Math.max(1, Math.ceil(result.total / limit)) : 1;

  function selectTab(nextTab: Tab) {
    if (nextTab !== tab) setShowCode(false);
    setTab(nextTab);
  }

  useEffect(() => {
    if (tab !== "accounts" && tab !== "bulk-accounts") return;
    const controller = new AbortController();
    void request<Page>(query, { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) {
        setListing({ key: listKey, data });
        setSyntheticEnabled(data.synthetic_enabled);
      } })
      .catch(error => { if (!controller.signal.aborted) setListing({ key: listKey, error: getError(error) }); });
    return () => controller.abort();
  }, [query, listKey, tab]);

  async function run(operation: () => Promise<void>) {
    setBusy(true);
    setFailure("");
    setFeedbackTab(tab);
    setNotice("");
    try { await operation(); }
    catch (error) { setFailure(getError(error)); }
    finally { setBusy(false); }
  }

  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    setIssued(undefined);
    void run(async () => {
      const created = await request<Activation>("", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ full_name: fields.get("name"), email: fields.get("email"), role,
          is_active: fields.has("active"), confirm_administrator: fields.has("confirm") }) });
      setIssued({ tab: "create-account", activation: created });
      setShowCode(true);
      setNotice("Account created. Share the activation code privately.");
      form.reset();
      setRole("employee");
      setRefresh(value => value + 1);
    });
  }

  function processFile(confirmed: boolean) {
    if (!file || (confirmed && !preview)) return;
    const format = file.name.toLowerCase().split(".").at(-1);
    void run(async () => {
      if (format !== "csv" && format !== "xlsx") throw new Error("Select a CSV or XLSX file.");
      if (file.size > 2 * 1024 * 1024) throw new Error("Import files must be at most 2 MiB.");
      if (confirmed && preview) {
        const report = await request<ImportResult>(`/import/confirm?format=${format}`, {
          method: "POST", body: file, headers: { "X-Import-Confirmation": preview.confirmation },
        });
        setImported(report);
        setPreview(undefined);
        setNotice(`${report.created} created, ${report.skipped} skipped.`);
        setRefresh(value => value + 1);
      } else {
        setImported(undefined);
        setPreview(await request<Preview>(`/import/preview?format=${format}`, { method: "POST", body: file }));
      }
    });
  }

  function downloadFrom(path: string, name: string) {
    void run(async () => saveFile(await (await check(await authFetch(base + path))).blob(), name));
  }

  const activation = issued?.tab === tab ? issued.activation : undefined;
  const credential = activation && (showCode ? <div className="account-credential">
    <label>Activation code for {activation.email}<input readOnly value={activation.activation_token} /></label>
    <button type="button" onClick={() => downloadActivations([activation])}>Download activation code</button>
    <button type="button" onClick={() => setShowCode(false)}>Hide code</button>
  </div> : <button type="button" onClick={() => setShowCode(true)}>Show activation code</button>);

  return <WorkspaceShell employee={employee} workspace="Administration" navigationLabel="Administration sections"
    onLogout={onLogout} groups={[
      { label: "Account administration", items: [
        { label: "Account directory", icon: "people", active: tab === "accounts", action: () => selectTab("accounts") },
        { label: "Manual provisioning", icon: "add", active: tab === "create-account", action: () => selectTab("create-account") },
        { label: "Bulk account import", icon: "upload", active: tab === "bulk-accounts", action: () => selectTab("bulk-accounts") },
        { label: "Account handoffs", icon: "people", active: tab === "account-handoffs", action: () => selectTab("account-handoffs") },
      ] },
      { label: "Workspaces", items: [
        { label: "My employee profile", icon: "person", to: "/dashboard" },
      ] },
    ]}>
    <main className="account-administration">
    <header className="account-heading">
      <h1>Account administration</h1>
      <p>Manage account activation, employment access and HR-approved account linkage.</p>
    </header>
    <div role="tablist" aria-label="Administration sections" className="account-actions account-tabs">
      {tabs.map(({ id, label }, index) => <button key={id} type="button" role="tab" id={`account-tab-${id}`}
        aria-controls={id} aria-selected={tab === id} tabIndex={tab === id ? 0 : -1}
        onClick={() => selectTab(id)}
        onKeyDown={event => {
          const last = tabs.length - 1;
          const next = event.key === "ArrowRight" ? (index + 1) % tabs.length
            : event.key === "ArrowLeft" ? (index + last) % tabs.length
              : event.key === "Home" ? 0 : event.key === "End" ? last : undefined;
          if (next === undefined) return;
          event.preventDefault();
          const nextTab = tabs[next].id;
          selectTab(nextTab);
          document.getElementById(`account-tab-${nextTab}`)?.focus();
        }}>{label}</button>)}
    </div>
    {feedbackTab === tab && failure && <p className="account-feedback" role="alert">{failure}</p>}
    {feedbackTab === tab && notice && <p className="account-feedback" role="status">{notice}</p>}
    <section id="account-handoffs" className="account-panel" role="tabpanel"
      aria-labelledby="account-tab-account-handoffs" hidden={tab !== "account-handoffs"}>
      {tab === "account-handoffs" && <AccountHandoffReview />}
    </section>
    <section id="accounts" className="account-panel" role="tabpanel" aria-labelledby="account-tab-accounts" hidden={tab !== "accounts"}>
      <p>Find linked or standalone accounts here. Open Review employment access to inspect eligibility and authorize a rehire when required.</p>
      <form className="account-actions account-toolbar" onSubmit={event => {
        event.preventDefault();
        setFilter(search.trim());
        setPage(1);
      }}>
        <label>Search accounts<input value={search} onChange={event => setSearch(event.target.value)} /></label>
        <button type="submit">Search</button>
        <label>Accounts per page<select aria-label="Accounts per page" value={limit} onChange={event => {
          setLimit(Number(event.target.value)); setPage(1);
        }}>
          {[10, 25, 50].map(size => <option key={size} value={size}>{size}</option>)}
        </select></label>
      </form>
      {listError && <p role="alert">{listError} <button type="button" onClick={() => setRefresh(value => value + 1)}>Retry list</button></p>}
      {!result && !listError && <p role="status">Loading accounts…</p>}
      {result && <>
        <div className="account-table account-directory"><table>
        <thead><tr><th scope="col">Name</th><th scope="col">Email</th><th scope="col">Role</th><th scope="col">Status</th></tr></thead>
        <tbody>{result.accounts.map(account => <tr key={account.id}>
          <td>{account.full_name}</td><td>{account.email}</td><td className="account-role">{account.role}</td>
          <td><div className="account-row-status">{account.pending_activation ? <>
            <Status state="pending_activation">Pending activation</Status>
            <DialogTrigger onClose={() => setFailure("")} title="Renew code" context={account.full_name + " · " + account.email} busy={busy}
              description="Issue a new activation code and invalidate the previous code.">
              {failure && <p role="alert">{failure}</p>}
              <DialogActions busy={busy}><button type="button" disabled={busy} onClick={() => void run(async () => {
              const activation = await request<Activation>(`/${account.id}/activation`, { method: "POST" });
              setIssued({ tab: "accounts", activation });
              setShowCode(true);
              setRefresh(value => value + 1);
              setNotice("New activation code issued. The previous code is invalid.");
            })}>Issue new code</button></DialogActions></DialogTrigger>
          </> : <Status tone={account.is_active ? "success" : "neutral"}>{account.is_active ? "Active" : "Inactive"}</Status>}
          {result.employment_access_available && <button type="button" onClick={() => setAccessAccount(account)}>Review employment access</button>}
          </div></td>
        </tr>)}</tbody>
        </table>{result.accounts.length === 0 && <p>No matching accounts.</p>}</div>
        <div className="account-list-footer">
        <p role="status">{result.accounts.length ? `Showing ${(result.page - 1) * limit + 1}–${(result.page - 1) * limit + result.accounts.length} of ${result.total} accounts`
          : `Showing 0 of ${result.total} accounts`}</p>
          <AccountPagination page={result.page} pageCount={pageCount} change={setPage} />
        </div>
      </>}
      {tab === "accounts" && credential}
      {accessAccount && tab === "accounts" && <EmploymentAccessPanel key={accessAccount.id} account={accessAccount}
        ownId={employee.id} close={() => setAccessAccount(undefined)} onSaved={() => setRefresh(value=>value+1)} />}
    </section>
    <section id="create-account" className="account-panel" role="tabpanel" aria-labelledby="account-tab-create-account" hidden={tab !== "create-account"}>
      <h2>Create account</h2>
      <p>For a verified HR personnel record, use Account handoffs to provision or link the account. Manual provisioning creates an account directly. Activation and employment eligibility are separate.</p>
      <DialogTrigger title="Provision account" busy={busy} key={refresh}
        description="Create an account and issue its private activation code. Employment eligibility is checked separately."
        onClose={() => { setRole("employee"); setFailure(""); }}>
      <form onSubmit={create}>
        <div className="account-fields">
          <label>Full name<input name="name" required maxLength={150} /></label>
          <label>Email<input name="email" type="text" inputMode="email" required maxLength={255} /></label>
          <label>Role<select aria-label="Role" value={role} onChange={event => setRole(event.target.value as Role)}>
            <option value="employee">Employee</option><option value="manager">Manager</option>
            <option value="hr">HR</option><option value="admin">Administrator</option>
          </select></label>
        </div>
        <label className="account-check"><input name="active" type="checkbox" defaultChecked /> Enable sign-in after activation</label>
        {role === "admin" && <label className="account-check"><input name="confirm" type="checkbox" required /> Grant administrator access</label>}
        {feedbackTab === tab && failure && <p role="alert">{failure}</p>}
        <DialogActions busy={busy}><button type="submit" disabled={busy}>Create account</button></DialogActions>
      </form></DialogTrigger>
      {tab === "create-account" && credential}
    </section>
    <section id="bulk-accounts" className="account-panel" role="tabpanel" aria-labelledby="account-tab-bulk-accounts" hidden={tab !== "bulk-accounts"}>
      <h2>Import accounts</h2>
      <p>Preview and validate the file before confirming. Imported accounts still require activation and eligible access. Use HR handoffs for verified personnel linkage.</p>
      <p>Preview a CSV or XLSX file before confirming. Activation codes expire after 48 hours. Share them privately.</p>
      <div className="account-actions account-import-actions">
        <button type="button" disabled={busy} onClick={() => downloadFrom("/import/template", "skillpool-accounts-template.csv")}>Download template</button>
        <label>Account file<input type="file" accept=".csv,.xlsx" disabled={busy} onChange={event => {
          setFile(event.target.files?.[0]); setPreview(undefined); setImported(undefined);
        }} /></label>
        <button className="account-primary" type="button" disabled={!file || busy} onClick={() => processFile(false)}>Preview import</button>
      </div>
      {preview && <>
        <p role="status">{preview.counts.valid} valid, {preview.counts.invalid} invalid, {preview.counts.conflict} conflicts.</p>
        <ImportRows key={preview.confirmation} rows={preview.rows} />
        <button className="account-primary account-confirm" type="button" disabled={!preview.counts.valid || busy} onClick={() => processFile(true)}>Confirm import of {preview.counts.valid} {preview.counts.valid === 1 ? "account" : "accounts"}</button>
      </>}
      {imported && <>
        <ImportRows key="import-results" rows={imported.rows} />
        <div className="account-actions">
          <button type="button" onClick={() => saveCsv([["row", "email", "status", "message"],
            ...imported.rows.filter(row => row.status !== "created").map(row => [row.row, row.email, row.status, row.message])],
          "skillpool-import-errors.csv")}>Download error report</button>
          <button type="button" disabled={!imported.activations.length} onClick={() => downloadActivations(imported.activations)}>Download activation codes</button>
          <button type="button" onClick={() => setImported(undefined)}>Clear import results</button>
        </div>
      </>}
    {syntheticEnabled && <section className="account-synthetic">
      <h3>Synthetic development data</h3>
      <p>Download fictional employee identities, then preview and confirm the file using Import accounts.</p>
      <div className="account-actions account-import-actions">
        <label>Synthetic employee count<select value={count} onChange={event => setCount(event.target.value)}>
          <option>100</option><option>250</option><option>500</option>
        </select></label>
        <button type="button" disabled={busy} onClick={() => downloadFrom(`/synthetic?count=${count}`, "skillpool-synthetic-accounts.csv")}>Generate synthetic CSV</button>
      </div>
    </section>}
    </section>
    </main>
  </WorkspaceShell>;
}

export function AccountActivation({ children }: { children?: ReactNode }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);
  async function activate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    setBusy(true);
    setError("");
    try {
      if (values.get("password") !== values.get("confirmation")) throw new Error("Passwords must match.");
      await check(await fetch(API_BASE_URL + "/auth/activate", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: String(values.get("code")).trim(), password: values.get("password") }) }));
      form.reset();
      setDone(true);
    } catch (failure) { setError(getError(failure)); }
    finally { setBusy(false); }
  }
  return <main className="login-page"><section className="login-card activation-card" aria-labelledby="activation-heading">
    {children}<h1 id="activation-heading">Activate account</h1>
    {done ? <p role="status">Password set. You can sign in when your account is active.</p> : <form onSubmit={activate}>
      <label>Activation code<input name="code" required autoComplete="off" spellCheck={false} /></label>
      <label>New password<input name="password" type="password" required minLength={12} maxLength={128} autoComplete="new-password" /></label>
      <label>Confirm password<input name="confirmation" type="password" required autoComplete="new-password" /></label>
      {error && <p role="alert">{error}</p>}
      <button className="login-submit" type="submit" disabled={busy}>Set password</button>
    </form>}
    <Link className="activation-sign-in" to="/login">Go to sign in</Link>
  </section></main>;
}
