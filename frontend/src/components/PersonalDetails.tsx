import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { authFetch } from "../api/authFetch";

const fields = [
  { key: "full_name", label: "Full name", limit: 150, autoComplete: "name" },
  { key: "phone_number", label: "Phone number", limit: 40, autoComplete: "tel" },
  { key: "city", label: "Current city", limit: 120, autoComplete: "address-level2" },
  { key: "province", label: "Province or state", limit: 120, autoComplete: "address-level1" },
  { key: "country", label: "Country", limit: 80, autoComplete: "country-name" },
  { key: "residential_address", label: "Residential address", limit: 255, autoComplete: "address-line1", multiline: true },
  { key: "professional_summary", label: "Professional summary", limit: 2000, multiline: true },
] as const;
type Field = typeof fields[number]["key"];
type Profile = Record<Field, string | null> & { full_name: string; work_email: string };
type Draft = Record<Field, string>;
type FieldErrors = Partial<Record<Field, string>>;
type Issue = { loc?: string[]; msg: string };
const endpoint = "/employees/me/profile";

function toDraft(profile: Profile): Draft {
  return Object.fromEntries(fields.map(({ key }) => [key, profile[key] ?? ""])) as Draft;
}

function checkedProfile(data: unknown): Profile {
  if (!data || typeof data !== "object" || !("work_email" in data) || typeof data.work_email !== "string"
      || !("full_name" in data) || typeof data.full_name !== "string"
      || fields.some(({ key }) => {
        const value = (data as Record<string, unknown>)[key];
        return value !== null && typeof value !== "string";
      })) {
    throw new Error("The profile service returned an unexpected response. Try again.");
  }
  return data as Profile;
}

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Personal details could not be saved.";
}

export default function PersonalDetails({ onNameSaved }: { onNameSaved?: (name: string) => void }) {
  const [profile, setProfile] = useState<Profile>();
  const [draft, setDraft] = useState<Draft>();
  const [errors, setErrors] = useState<FieldErrors>({});
  const [failure, setFailure] = useState("");
  const [notice, setNotice] = useState("");
  const [retry, setRetry] = useState(0);
  const [saving, setSaving] = useState(false);
  const pending = useRef(false);
  const form = useRef<HTMLFormElement>(null);
  const editButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    void (async () => {
      try {
        const response = await authFetch(endpoint, { signal: controller.signal });
        const data = await response.json().catch(() => null);
        if (!response.ok) throw new Error(typeof data?.detail === "string" ? data.detail : "Personal details could not be loaded.");
        if (!controller.signal.aborted) setProfile(checkedProfile(data));
      } catch (error) {
        if (!controller.signal.aborted) setFailure(errorMessage(error));
      }
    })();
    return () => controller.abort();
  }, [retry]);

  function closeEditor() {
    setDraft(undefined);
    setErrors({});
    setFailure("");
    requestAnimationFrame(() => editButton.current?.focus());
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profile || !draft || pending.current) return;
    const changes = Object.fromEntries(fields.flatMap(({ key }) => {
      const value = draft[key].trim();
      return draft[key] === (profile[key] ?? "") ? [] : [[key, value || null]];
    }));
    setNotice("");
    setFailure("");
    if (!draft.full_name.trim()) {
      setErrors({ full_name: "Enter your full name." });
      (form.current?.elements.namedItem("full_name") as HTMLElement | null)?.focus();
      return;
    }
    if (!Object.keys(changes).length) {
      closeEditor();
      return;
    }
    pending.current = true;
    setSaving(true);
    setErrors({});
    try {
      const response = await authFetch(endpoint, {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(changes),
      });
      const data = await response.json().catch(() => null);
      if (!response.ok) {
        if (response.status === 422 && Array.isArray(data?.detail)) {
          const issues: Issue[] = data.detail;
          const fieldErrors = Object.fromEntries(fields.flatMap(({ key }) => {
            const issue = issues.find(item => item.loc?.[1] === key);
            return issue ? [[key, issue.msg.replace(/^Value error, /, "")]] : [];
          }));
          setErrors(fieldErrors);
          const invalid = fields.find(({ key }) => fieldErrors[key])?.key;
          if (invalid) {
            setFailure("Correct the highlighted fields and try again.");
            requestAnimationFrame(() => (form.current?.elements.namedItem(invalid) as HTMLElement | null)?.focus());
            return;
          }
        }
        throw new Error(typeof data?.detail === "string" ? data.detail : "Personal details could not be saved. Try again.");
      }
      const saved = checkedProfile(data);
      setProfile(saved);
      onNameSaved?.(saved.full_name);
      closeEditor();
      setNotice("Personal details saved.");
    } catch (error) {
      setFailure(errorMessage(error));
    } finally {
      pending.current = false;
      setSaving(false);
    }
  }

  return <section className="dashboard-panel personal-details" aria-labelledby="employee-personal-details">
    <div className="dashboard-section-header">
      <h2 id="employee-personal-details">Personal details</h2>
      {profile && !draft && <button type="button" ref={editButton} onClick={() => {
        setNotice(""); setFailure(""); setDraft(toDraft(profile));
      }}>Edit personal details</button>}
    </div>
    {notice && <p role="status">{notice}</p>}
    {failure && <p className="personal-details-error" role="alert">{failure}</p>}
    {!profile && (failure ? <button type="button" onClick={() => {
      setFailure(""); setRetry(value => value + 1);
    }}>Retry</button> : <p role="status">Loading personal details…</p>)}
    {profile && (draft ? <form ref={form} onSubmit={save} noValidate aria-busy={saving}>
      <div className="personal-details-grid">
        {fields.map(field => {
          const key = field.key;
          const invalid = errors[key];
          const props = {
            id: `personal-${key}`, name: key, value: draft[key], maxLength: field.limit, disabled: saving,
            "aria-invalid": Boolean(invalid), "aria-describedby": invalid ? `personal-${key}-error` : undefined,
            onChange: (event: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
              setDraft({ ...draft, [key]: event.target.value });
              setErrors(current => ({ ...current, [key]: undefined }));
            },
          };
          return <div key={key} className={"multiline" in field ? "personal-details-wide" : undefined}>
            <label htmlFor={props.id}>{field.label}</label>
            {"multiline" in field ? <textarea {...props} rows={key === "professional_summary" ? 5 : 3}
              autoComplete={"autoComplete" in field ? field.autoComplete : undefined} />
              : <input {...props} type={key === "phone_number" ? "tel" : "text"}
                autoComplete={field.autoComplete} required={key === "full_name"} autoFocus={key === "full_name"} />}
            {invalid && <span className="personal-details-error" id={`personal-${key}-error`}>{invalid}</span>}
          </div>;
        })}
      </div>
      <div className="personal-details-actions">
        <button type="submit" disabled={saving}>{saving ? "Saving…" : "Save personal details"}</button>
        <button type="button" disabled={saving} onClick={closeEditor}>Cancel</button>
      </div>
    </form> : <dl className="personal-details-grid">
      {fields.filter(({ key }) => key !== "full_name").map(field =>
        <div key={field.key} className={"multiline" in field ? "personal-details-wide" : undefined}>
          <dt>{field.label}</dt><dd>{profile[field.key] || "Not provided"}</dd>
        </div>)}
    </dl>)}
  </section>;
}
