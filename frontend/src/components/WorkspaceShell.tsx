import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";
import type { Employee } from "../App";
import ThemeControl from "./ThemeControl";
import WorkspaceBrand from "./WorkspaceBrand";
import { ReportingNotices } from "../features/hr/ReportingCorrections";
import "./WorkspaceShell.css";

const icons = {
  home: "M3 10l9-7 9 7v10H3z M9 20v-6h6v6",
  person: "M20 21a8 8 0 0 0-16 0 M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0",
  work: "M3 7h18v13H3z M8 7V4h8v3 M3 12h18 M10 12v2h4v-2",
  inbox: "M4 4h16l2 11v5H2v-5z M2 15h6l2 3h4l2-3h6",
  calendar: "M3 6h18v15H3z M7 3v6 M17 3v6 M3 11h18",
  chart: "M3 3v18h18 M7 17v-4 M12 17V9 M17 17V6",
  review: "M7 4h10v3h4v14H3V7h4z M7 11h10 M7 15h10",
  search: "M19 11a8 8 0 1 1-16 0 8 8 0 0 1 16 0 M17 17l4 4",
  chat: "M3 4h18v12H9l-6 5z M7 9h10 M7 12h7",
  people: "M16 21H3v-3a4 4 0 0 1 4-4h5a4 4 0 0 1 4 4z M13 7a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0 M17 4a3 3 0 0 1 0 6 M21 21v-3a4 4 0 0 0-4-4",
  add: "M12 4v16 M4 12h16",
  upload: "M12 16V3 M7 8l5-5 5 5 M4 15v6h16v-6",
  menu: "M3 6h18 M3 12h18 M3 18h18",
  panel: "M3 4h18v16H3z M9 4v16 M16 9l-3 3 3 3",
  close: "M5 5l14 14 M19 5L5 19",
  exit: "M10 3H4v18h6 M9 12h11 M16 8l4 4-4 4",
};

type Icon = keyof typeof icons;
export type WorkspaceItem = {
  label: string; icon: Icon; active?: boolean; current?: boolean; focusesDestination?: boolean; disabled?: boolean; badge?: ReactNode;
} & ({ to: string; beforeNavigate?: () => boolean } | { action: () => void | boolean });
export type WorkspaceGroup = { label: string; items: WorkspaceItem[] };

function SymbolIcon({ icon }: { icon: Icon }) {
  return <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor"
    strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={icons[icon]} /></svg>;
}

function savedCollapse() {
  try { return localStorage.getItem("skillpool-sidebar") === "collapsed"; }
  catch { return false; }
}

export default function WorkspaceShell({ employee, workspace, groups, onLogout, logoutDisabled, navigationLabel, home, children }: {
  employee: Employee; workspace: string; groups: WorkspaceGroup[]; onLogout: () => void | boolean;
  logoutDisabled?: boolean; navigationLabel: string; home?: { to: string } | { action: () => boolean }; children: ReactNode;
}) {
  const [collapsed, setCollapsed] = useState(savedCollapse);
  const [drawerKey, setDrawerKey] = useState<string | null>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const close = useRef<HTMLButtonElement>(null);
  const location = useLocation();
  const open = drawerKey === location.key;

  function closeDrawer(restoreFocus = true) {
    setDrawerKey(null);
    if (restoreFocus) requestAnimationFrame(() => opener.current?.focus());
  }

  useEffect(() => {
    if (!open) return;
    close.current?.focus();
    const media = window.matchMedia?.("(min-width: 980px)");
    const resize = () => { if (media?.matches) setDrawerKey(null); };
    media?.addEventListener("change", resize);
    return () => media?.removeEventListener("change", resize);
  }, [open]);

  function drawerKeys(event: KeyboardEvent<HTMLElement>) {
    if (!open) return;
    if (event.key === "Escape") {
      event.preventDefault();
      closeDrawer();
    } else if (event.key === "Tab") {
      const controls = [...event.currentTarget.querySelectorAll<HTMLElement>("a[href], button:not([disabled])")]
        .filter(element => element.getClientRects().length);
      const first = controls[0];
      const last = controls.at(-1);
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault(); last?.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault(); first?.focus();
      }
    }
  }

  return <div className="workspace-shell" data-collapsed={collapsed} data-drawer={open}>
    {open && <div className="workspace-drawer-shade" onClick={() => closeDrawer()} aria-hidden="true" />}
    <aside id="workspace-navigation" className="workspace-sidebar" role={open ? "dialog" : undefined}
      aria-label={open ? "Workspace navigation menu" : undefined} aria-modal={open || undefined} onKeyDown={drawerKeys}>
      <div className="workspace-sidebar-head">
        {home && "to" in home ? <Link className="workspace-sidebar-brand" to={home.to}
          onClick={() => { if (open) closeDrawer(); }}><WorkspaceBrand context={workspace} /></Link>
          : home ? <button type="button" className="workspace-sidebar-brand" onClick={() => {
            if (home.action() && open) closeDrawer();
          }}><WorkspaceBrand context={workspace} /></button>
            : <div className="workspace-sidebar-brand"><WorkspaceBrand context={workspace} /></div>}
        <button type="button" className="workspace-drawer-close" ref={close} aria-label="Close navigation" onClick={() => closeDrawer()}>
          <SymbolIcon icon="close" />
        </button>
      </div>
      <nav aria-label={navigationLabel} className="workspace-nav">
        {groups.filter(group => group.items.length).map(group => <div className="workspace-nav-group" key={group.label}>
          <p>{group.label}</p>
          {group.items.map(item => {
            const props = { className: "workspace-nav-item", title: item.label,
              "aria-current": (item.current ?? item.active) ? "page" as const : undefined };
            const content = <><SymbolIcon icon={item.icon} /><span className="workspace-nav-label">{item.label}</span>{item.badge}</>;
            return "to" in item ? <Link {...props} key={item.label} to={item.to} onClick={event => {
              if (item.beforeNavigate?.() === false) event.preventDefault();
              else if (open) closeDrawer(false);
            }}>{content}</Link> : <button {...props} key={item.label} type="button" disabled={item.disabled}
              aria-pressed={item.active} onClick={() => { if (item.action() !== false && open) closeDrawer(!item.focusesDestination); }}>{content}</button>;
          })}
        </div>)}
      </nav>
      <div className="workspace-sidebar-footer">
        <div className="workspace-identity">
          <span className="workspace-avatar" aria-hidden="true">{employee.full_name.trim().split(/\s+/).slice(0, 2).map(part => part[0]).join("").toUpperCase()}</span>
          <div className="workspace-identity-copy"><strong>{employee.full_name}</strong><span>{employee.role}</span></div>
        </div>
        <button type="button" className="workspace-nav-item" disabled={logoutDisabled} title="Sign Out"
          onClick={() => { if (onLogout() !== false && open) closeDrawer(); }}>
          <SymbolIcon icon="exit" /><span className="workspace-nav-label">Sign Out</span>
        </button>
      </div>
    </aside>
    <div className="workspace-body" inert={open}>
      <header className="workspace-topbar">
        <div className="workspace-topbar-inner">
          <button ref={opener} type="button" className="workspace-mobile-toggle" aria-label="Open navigation"
            aria-controls="workspace-navigation" aria-expanded={open} onClick={() => setDrawerKey(location.key)}>
            <SymbolIcon icon="menu" />
          </button>
          <button type="button" className="workspace-collapse" aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-controls="workspace-navigation" aria-expanded={!collapsed} onClick={() => {
              const next = !collapsed;
              setCollapsed(next);
              try { localStorage.setItem("skillpool-sidebar", next ? "collapsed" : "expanded"); } catch { /* Session-only preference. */ }
            }}><SymbolIcon icon="panel" /></button>
          <span className="workspace-current">{workspace}</span>
          {employee.reporting_corrections_available && <ReportingNotices key={employee.id} />}
          <ThemeControl />
        </div>
      </header>
      <div className="workspace-content">{children}</div>
    </div>
  </div>;
}
