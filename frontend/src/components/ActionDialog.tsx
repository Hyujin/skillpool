import { createContext, useContext, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { RecordContext } from "./recordContext";
import "./ActionDialog.css";

const CancelContext = createContext<() => void>(() => {});

type DialogProps = {
  title: string;
  context?: string | null;
  description?: string;
  busy: boolean;
  children: ReactNode;
  onClose: () => void;
};

export function ActionDialog({ title, context, description, busy, children, onClose }: DialogProps) {
  const record = useContext(RecordContext);
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const dirty = useRef(false);
  const id = useId();
  function cancel() {
    if (busy || (dirty.current && !window.confirm("Discard your unsaved changes?"))) return;
    onClose();
  }

  useLayoutEffect(() => {
    const element = dialog.current!;
    const opener = document.activeElement;
    const root = document.documentElement;
    const previous = root.style.overflow;
    const x = window.scrollX, y = window.scrollY;
    root.style.overflow = "hidden";
    if (element.showModal) element.showModal();
    else element.setAttribute("open", "");
    heading.current?.focus({ preventScroll: true });
    return () => {
      element.close?.();
      root.style.overflow = previous;
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus({ preventScroll: true });
      if (window.scrollX !== x || window.scrollY !== y) window.scrollTo(x, y);
    };
  }, []);

  return <dialog ref={dialog} className="action-dialog" aria-labelledby={id}
    onCancel={event => { event.preventDefault(); cancel(); }}
    onInputCapture={() => { dirty.current = true; }}
    onChangeCapture={() => { dirty.current = true; }}
    onSubmitCapture={event => { if (busy) { event.preventDefault(); event.stopPropagation(); } }}>
    <header className="action-heading">
      <div><h3 ref={heading} tabIndex={-1} id={id}>{title}</h3>
        {(context || record) && <p>{[record, context].filter(Boolean).join(" · ")}</p>}
      </div>
      <button type="button" aria-label="Close dialog" disabled={busy} onClick={cancel}>×</button>
    </header>
    <div className="action-content" aria-busy={busy}>
      {description && <p>{description}</p>}
      <CancelContext.Provider value={cancel}>{children}</CancelContext.Provider>
    </div>
  </dialog>;
}

export function DialogActions({ children, busy }: { children: ReactNode; busy: boolean }) {
  const cancel = useContext(CancelContext);
  return <footer className="action-footer">
    {busy && <span role="status">Working…</span>}
    <button type="button" disabled={busy} onClick={cancel}>Cancel</button>
    {children}
  </footer>;
}

export function DialogTrigger({ trigger, onClose, ...props }: Omit<DialogProps, "onClose"> & {
  trigger?: string; onClose?: () => void;
}) {
  const [open, setOpen] = useState(false);
  return <>
    <button type="button" aria-haspopup="dialog" disabled={props.busy} onClick={() => setOpen(true)}>
      {trigger ?? props.title}
    </button>
    {open && <ActionDialog {...props} onClose={() => { setOpen(false); onClose?.(); }} />}
  </>;
}
