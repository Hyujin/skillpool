import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { API_BASE_URL, authFetch } from "../../api/authFetch";
import ThemeControl from "../../components/ThemeControl";
import WorkspaceBrand from "../../components/WorkspaceBrand";
import "./AccountAdministration.css";

type Role = "employee" | "manager" | "admin";
type Account = { id: number; email: string; full_name: string; role: string; is_active: boolean; pending_activation: boolean };
type Activation = { id: number; email: string; activation_token: string };
type Row = { row: number; email: string; status: string; message: string; full_name?: string; role?: Role };
type Counts = { valid: number; invalid: number; conflict: number };
type Preview = { rows: Row[]; counts: Counts; confirmation: string };
type ImportResult = { rows: Row[]; created: number; skipped: number; activations: Activation[] };
type Page = { accounts: Account[]; next_after: number | null; synthetic_enabled: boolean };
const base = "/administration/accounts";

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
    <div className="account-table"><table>
      <caption>Import rows</caption>
      <thead><tr><th scope="col">Row</th><th scope="col">Name or email</th><th scope="col">Role</th><th scope="col">Result</th></tr></thead>
      <tbody>{rows.slice(page * 25, (page + 1) * 25).map((row, index) => (
        <tr key={`${row.row}:${index}`}><td>{row.row}</td><td>{row.full_name ? `${row.full_name} · ${row.email}` : row.email}</td>
          <td>{row.role}</td><td>{row.status}{row.message && ` · ${row.message}`}</td></tr>
      ))}</tbody>
    </table></div>
    <div className="account-actions">
      <button type="button" disabled={!page} onClick={() => setPage(value => value - 1)}>Previous rows</button>
      <button type="button" disabled={(page + 1) * 25 >= rows.length} onClick={() => setPage(value => value + 1)}>Next rows</button>
    </div>
  </>;
}

export default function AccountAdministration({ onLogout }: { onLogout: () => void }) {
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState("");
  const [pages, setPages] = useState([0]);
  const [result, setResult] = useState<Page>();
  const [listError, setListError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [role, setRole] = useState<Role>("employee");
  const [issued, setIssued] = useState<Activation>();
  const [file, setFile] = useState<File>();
  const [preview, setPreview] = useState<Preview>();
  const [imported, setImported] = useState<ImportResult>();
  const [count, setCount] = useState("100");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [failure, setFailure] = useState("");
  const after = pages.at(-1) ?? 0;

  useEffect(() => {
    const controller = new AbortController();
    void request<Page>(`?q=${encodeURIComponent(filter)}&after=${after}`, { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) { setResult(data); setListError(""); } })
      .catch(error => { if (!controller.signal.aborted) setListError(getError(error)); });
    return () => controller.abort();
  }, [filter, after, refresh]);

  async function run(operation: () => Promise<void>) {
    setBusy(true);
    setFailure("");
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
      setIssued(created);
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

  return <main className="account-administration">
    <header className="account-actions">
      <WorkspaceBrand context="Administration" />
      <ThemeControl />
      <Link to="/manager">Manager workspace</Link>
      <button type="button" onClick={onLogout}>Sign Out</button>
    </header>
    <h1>Account administration</h1>
    {failure && <p role="alert">{failure}</p>}
    {notice && <p role="status">{notice}</p>}
    <section className="account-panel" aria-labelledby="accounts">
      <h2 id="accounts">Accounts</h2>
      <form className="account-actions" onSubmit={event => {
        event.preventDefault();
        setFilter(search.trim());
        setPages([0]);
      }}>
        <label>Search accounts<input value={search} onChange={event => setSearch(event.target.value)} /></label>
        <button>Search</button>
      </form>
      {listError && <p role="alert">{listError} <button type="button" onClick={() => setRefresh(value => value + 1)}>Retry list</button></p>}
      {!result && !listError && <p role="status">Loading accounts…</p>}
      {result && <div className="account-table"><table>
        <thead><tr><th scope="col">Name</th><th scope="col">Email</th><th scope="col">Role</th><th scope="col">Status</th></tr></thead>
        <tbody>{result.accounts.map(account => <tr key={account.id}>
          <td>{account.full_name}</td><td>{account.email}</td><td>{account.role}</td>
          <td>{account.pending_activation ? <>
            Pending activation <button type="button" disabled={busy} onClick={() => void run(async () => {
              setIssued(await request<Activation>(`/${account.id}/activation`, { method: "POST" }));
              setNotice("New activation code issued. The previous code is invalid.");
            })}>Renew code</button>
          </> : account.is_active ? "Active" : "Inactive"}</td>
        </tr>)}</tbody>
      </table>{result.accounts.length === 0 && <p>No matching accounts.</p>}</div>}
      <div className="account-actions">
        <button type="button" disabled={pages.length < 2} onClick={() => setPages(value => value.slice(0, -1))}>Previous accounts</button>
        <button type="button" disabled={result?.next_after == null} onClick={() => {
          if (result?.next_after != null) setPages(value => [...value, result.next_after!]);
        }}>Next accounts</button>
      </div>
    </section>
    <section className="account-panel" aria-labelledby="create-account">
      <h2 id="create-account">Create account</h2>
      <form onSubmit={create}>
        <div className="account-fields">
          <label>Full name<input name="name" required maxLength={150} /></label>
          <label>Email<input name="email" type="text" inputMode="email" required maxLength={255} /></label>
          <label>Role<select aria-label="Role" value={role} onChange={event => setRole(event.target.value as Role)}>
            <option value="employee">Employee</option><option value="manager">Manager</option><option value="admin">Administrator</option>
          </select></label>
        </div>
        <label className="account-check"><input name="active" type="checkbox" defaultChecked /> Enable sign-in after activation</label>
        {role === "admin" && <label className="account-check"><input name="confirm" type="checkbox" required /> Grant administrator access</label>}
        <button disabled={busy}>Create account</button>
      </form>
      {issued && <div className="account-credential">
        <label>Activation code for {issued.email}<input readOnly value={issued.activation_token} /></label>
        <button type="button" onClick={() => downloadActivations([issued])}>Download activation code</button>
        <button type="button" onClick={() => setIssued(undefined)}>Hide code</button>
      </div>}
    </section>
    <section className="account-panel" aria-labelledby="bulk-accounts">
      <h2 id="bulk-accounts">Import accounts</h2>
      <p>Preview a CSV or XLSX file before confirming. Activation codes expire after 48 hours. Share them privately.</p>
      <div className="account-actions">
        <button type="button" disabled={busy} onClick={() => downloadFrom("/import/template", "skillpool-accounts-template.csv")}>Download template</button>
        <label>Account file<input type="file" accept=".csv,.xlsx" disabled={busy} onChange={event => {
          setFile(event.target.files?.[0]); setPreview(undefined); setImported(undefined);
        }} /></label>
        <button type="button" disabled={!file || busy} onClick={() => processFile(false)}>Preview import</button>
      </div>
      {preview && <>
        <p role="status">{preview.counts.valid} valid, {preview.counts.invalid} invalid, {preview.counts.conflict} conflicts.</p>
        <ImportRows key={preview.confirmation} rows={preview.rows} />
        <button type="button" disabled={!preview.counts.valid || busy} onClick={() => processFile(true)}>Confirm import of {preview.counts.valid} accounts</button>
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
    </section>
    {result?.synthetic_enabled && <section className="account-panel">
      <h2>Synthetic development data</h2>
      <p>Download fictional employee identities, then preview and confirm the file using Import accounts.</p>
      <div className="account-actions">
        <label>Synthetic employee count<select value={count} onChange={event => setCount(event.target.value)}>
          <option>100</option><option>250</option><option>500</option>
        </select></label>
        <button type="button" disabled={busy} onClick={() => downloadFrom(`/synthetic?count=${count}`, "skillpool-synthetic-accounts.csv")}>Generate synthetic CSV</button>
      </div>
    </section>}
  </main>;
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
  return <main className="login-page"><section className="login-card">
    {children}<h1>Activate account</h1>
    {done ? <p role="status">Password set. You can sign in when your account is active.</p> : <form onSubmit={activate}>
      <label>Activation code<input name="code" required autoComplete="off" spellCheck={false} /></label>
      <label>New password<input name="password" type="password" required minLength={12} maxLength={128} autoComplete="new-password" /></label>
      <label>Confirm password<input name="confirmation" type="password" required autoComplete="new-password" /></label>
      {error && <p role="alert">{error}</p>}
      <button disabled={busy}>Set password</button>
    </form>}
    <Link to="/login">Go to sign in</Link>
  </section></main>;
}
