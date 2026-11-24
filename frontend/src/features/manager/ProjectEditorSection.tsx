import { useId, type ReactNode } from "react";

export default function ProjectEditorSection({ id, title, summary, roleIndex, expanded, toggle, error, disabled, children }: {
  id: string; title: string; expanded: boolean; toggle: () => void; error?: string;
  summary?: string; roleIndex?: number;
  disabled: boolean; children: ReactNode;
}) {
  const panelId = useId();
  const Heading = roleIndex === undefined ? "h3" : "h4";
  return <section className={`manager-editor-section${roleIndex === undefined ? "" : " manager-staffing-card"}`}
    data-editor-section={roleIndex === undefined ? id : undefined} data-staffing-role={roleIndex}>
    <Heading><button type="button" id={`${panelId}-heading`} aria-expanded={expanded} aria-controls={panelId}
      aria-describedby={!expanded && error ? `${panelId}-error` : undefined} onClick={toggle}>
      <span className="manager-editor-section-title">{title}{summary && <span className="manager-staffing-summary">{summary}</span>}</span>
      <span aria-hidden="true">{expanded ? "−" : "+"}</span>
    </button></Heading>
    {!expanded && error && <p id={`${panelId}-error`} className="manager-editor-issue">{error}</p>}
    <div id={panelId} role="region" aria-labelledby={`${panelId}-heading`} hidden={!expanded}>
      <fieldset disabled={disabled} aria-label={title}>
        {error && <p className="manager-editor-issue" role="alert">{error}</p>}
        {children}
      </fieldset>
    </div>
  </section>;
}
