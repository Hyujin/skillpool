import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { managerApi, ManagerApiError, type AnalystCriteria, type AnalystTurn, type ProposedRefinement, type RecommendationResults } from "../api/managerApi";
import RefinementProposal from "./RefinementProposal";

const starters = [
  "Why are there no eligible candidates?", "Who is the closest match?",
  "What skills are missing?", "What if required allocation is 50%?",
];
type Message = { identity: string; question: string; replyTo?: string; response: AnalystTurn };
const MAX_VISIBLE_TURNS = 40;

export default function AnalystChat({ projectId, criteria, results, outdated, onStale, baselineAllocation, onApply }: {
  projectId: number; criteria: AnalystCriteria; results: RecommendationResults | null;
  outdated: boolean; onStale: () => void; baselineAllocation?: number;
  onApply: (message: AnalystTurn, confirmed: ProposedRefinement) => Promise<boolean>;
}) {
  const identity = JSON.stringify([projectId, criteria, results?.workforce_fingerprint, results?.criteria_fingerprint]);
  const ready = !outdated && !!results?.workforce_fingerprint && !!results.criteria_fingerprint;
  const [history, setHistory] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [reply, setReply] = useState<Message | null>(null);
  const [active, setActive] = useState<{ identity: string; id: string } | null>(null);
  const [status, setStatus] = useState("");
  const [storageFailure, setStorageFailure] = useState<string | null>(null);
  const storageUnavailable = storageFailure === identity;
  const [copyStatus, setCopyStatus] = useState("");
  const [thread, setThread] = useState<AnalystTurn | null>(null);
  const [halt, setHalt] = useState<{ identity: string; reason: "limit" | "expired" } | null>(null);
  const expired = halt?.identity === identity;
  const atLimit = expired && halt.reason === "limit";
  const [dismissedProposal, setDismissedProposal] = useState<string | null>(null);
  const [automatic, setAutomatic] = useState<{ key: string; response?: AnalystTurn; error?: boolean } | null>(null);
  const [retryAnalysis, setRetryAnalysis] = useState(0);
  const analyzed = useRef(new Map<string, { response?: AnalystTurn; error?: boolean }>());
  const input = useRef<HTMLTextAreaElement>(null);
  const transcript = useRef<HTMLDivElement>(null);
  const nearBottom = useRef(true);
  useLayoutEffect(() => {
    const timeline = transcript.current;
    if (timeline && nearBottom.current) timeline.scrollTop = timeline.scrollHeight;
  }, [history]);
  const pending = useRef<AbortController | null>(null);
  const retry = useRef<{ key: string; id: string } | null>(null);
  const scope = useRef({ identity, ready });
  useLayoutEffect(() => {
    scope.current = { identity, ready };
    return () => {
      if (pending.current) {
        pending.current.abort(); pending.current = null;
        setActive(null);
      }
    };
  }, [identity, ready]);
  useEffect(() => {
    if (!ready) return;
    const controller = new AbortController();
    const timeout = window.setTimeout(async () => {
      const cached = analyzed.current.get(identity);
      if (cached) { setAutomatic({ key: identity, ...cached }); return; }
      setAutomatic({ key: identity });
      const [, appliedCriteria, workforce, fingerprint] = JSON.parse(identity) as [number, AnalystCriteria, string, string];
      const id = crypto.randomUUID();
      try {
        const response = await managerApi.analystTurn(projectId, {
          ...appliedCriteria, question: "Summarize current staffing evidence", automatic: true,
          client_turn_id: id, workforce_fingerprint: workforce, criteria_fingerprint: fingerprint,
          baseline_allocation: baselineAllocation,
        }, controller.signal);
        if (controller.signal.aborted) return;
        if (response.client_turn_id !== id || response.project_id !== projectId
            || response.project_version !== appliedCriteria.expected_version
            || response.workforce_fingerprint !== workforce || response.criteria_fingerprint !== fingerprint) {
          onStale();
          return;
        }
        if (analyzed.current.size >= MAX_VISIBLE_TURNS) {
          const oldest = analyzed.current.keys().next().value;
          if (oldest !== undefined) analyzed.current.delete(oldest);
        }
        analyzed.current.set(identity, { response, error: response.status === "unavailable" });
        setAutomatic({ key: identity, ...analyzed.current.get(identity) });
      } catch (error) {
        if (controller.signal.aborted) return;
        if (error instanceof ManagerApiError && error.status === 409) { onStale(); return; }
        analyzed.current.set(identity, { error: true });
        setAutomatic({ key: identity, error: true });
      }
    }, 0);
    return () => { window.clearTimeout(timeout); controller.abort(); };
  }, [identity, ready, projectId, baselineAllocation, retryAnalysis, onStale]);
  const loading = ready && active?.identity === identity;
  const currentReply = ready && reply?.identity === identity && reply.response.conversation_id === thread?.conversation_id ? reply : null;
  const latest = [...history].reverse().find(message => message.identity === identity && message.response.conversation_id === thread?.conversation_id);
  const suggestions = latest?.response.suggested_next_steps ?? starters;
  const activeThread = latest && ready ? thread : null;

  async function send(continueAtLimit = false) {
    const question = draft.trim();
    if (!ready || !results || !question || pending.current || (continueAtLimit ? !atLimit || !activeThread : expired)) return;
    const source = activeThread?.conversation_id;
    const retryKey = JSON.stringify([identity, source, currentReply?.response.message_id, question]);
    if (continueAtLimit && retry.current?.key !== retryKey) return;
    const controller = new AbortController();
    pending.current = controller;
    const turnId = retry.current?.key === retryKey ? retry.current.id : crypto.randomUUID();
    retry.current = { key: retryKey, id: turnId };
    const current = () => pending.current === controller && !controller.signal.aborted
      && scope.current.identity === identity && scope.current.ready;
    setActive({ identity, id: turnId }); setStatus(""); setCopyStatus(""); setStorageFailure(null);
    try {
      const response = await managerApi.analystTurn(projectId, {
        ...criteria, question, client_turn_id: turnId, conversation_id: source,
        ...(continueAtLimit ? { continue_at_limit: true } : {}),
        reply_to_message_id: currentReply?.response.message_id,
        workforce_fingerprint: results.workforce_fingerprint, criteria_fingerprint: results.criteria_fingerprint,
      }, controller.signal);
      if (!current()) return;
      const correctSegment = continueAtLimit
        ? response.continued_from_conversation_id === source && response.conversation_id !== source
        : !response.continued_from_conversation_id && (!source || response.conversation_id === source);
      if (response.project_id !== projectId || response.project_version !== criteria.expected_version
          || response.workforce_fingerprint !== results.workforce_fingerprint
          || response.criteria_fingerprint !== results.criteria_fingerprint || response.client_turn_id !== turnId
          || !correctSegment) {
        onStale(); return;
      }
      setHistory(previous => [...previous.slice(1 - MAX_VISIBLE_TURNS),
        { identity, question, response, replyTo: currentReply?.response.message_id }]);
      setThread(response); setDraft(""); setReply(null);
      setHalt(null);
      retry.current = null;
    } catch (error) {
      if (!current()) return;
      if (error instanceof ManagerApiError && error.status === 409 && error.code !== "chat_busy" && error.code !== "duplicate_turn") {
        onStale(); return;
      }
      if (error instanceof ManagerApiError && error.status === 410) {
        setHalt({ identity, reason: error.code === "conversation_limit_reached" ? "limit" : "expired" });
      }
      if (error instanceof ManagerApiError && error.status >= 500 && error.code !== "chat_busy") {
        setStorageFailure(identity);
        return;
      }
      setStatus(error instanceof ManagerApiError ? error.message : "Could not send your question. Try again.");
    } finally {
      if (current()) {
        pending.current = null;
        setActive(null);
        input.current?.focus({ preventScroll: true });
      }
    }
  }

  function choose(question: string, message?: Message) {
    setDraft(question); setReply(message ?? null); input.current?.focus();
  }

  async function copy(response: AnalystTurn) {
    try {
      await navigator.clipboard.writeText([
        "Summary", response.summary, ...(response.details.length ? ["Details", ...response.details] : []),
        ...(response.suggested_next_steps.length ? ["Suggested next steps", ...response.suggested_next_steps] : []),
      ].join("\n"));
      setCopyStatus("Response copied.");
    } catch {
      setCopyStatus("Could not copy this response.");
    }
  }

  function renderMessage(message: Message) {
    const { response } = message;
    const stale = !ready || message.identity !== identity;
    const canReply = !stale && !expired && response.conversation_id === thread?.conversation_id;
    return <div className="analyst-turn">
      <article className="analyst-question"><strong>You</strong>
        {message.replyTo && <small>Reply to an earlier response</small>}<p>{message.question}</p>
      </article>
      <article className="analyst-answer" aria-label="Gemma response">
        <div className="analyst-answer-heading"><strong>Gemma</strong>
          {stale && <span className="workspace-badge">Outdated evidence</span>}
          {response.scenario_allocation != null && <span className="workspace-badge">Hypothetical · {response.scenario_allocation}%</span>}
        </div>
        <p>{response.summary}</p>{renderDetails(response)}
        <div className="analyst-actions">
          <button type="button" disabled={!canReply || loading} onClick={() => choose("", message)}>Reply</button>
          <button type="button" onClick={() => void copy(response)}>Copy</button>
        </div>
      </article>
    </div>;
  }

  function renderDetails(response: AnalystTurn, allowSummaryExpansion = false) {
    return (allowSummaryExpansion || !!response.details.length) && <details><summary>Details</summary>
      {!!response.details.length && <ul>{response.details.map((detail, index) => <li key={index}>{detail}</li>)}</ul>}
    </details>;
  }

  const latestMessage = history.at(-1);
  const latestAnalysis = ready && automatic?.key === identity ? automatic : null;
  const displayedAnalysis = latestAnalysis?.response;
  const proposal = latestMessage?.response.proposal;
  return <section className="gemma-analysis analyst-chat" aria-label="Gemma AI Analyst">
    <header className="analyst-panel-header">
      <div className="workspace-section-heading"><h2>Gemma staffing analysis</h2><span className="workspace-badge">Local · Gemma 3 4B</span></div>
      {!ready && <div className="manager-state manager-state--warning">
        <p role={outdated ? "status" : undefined}>{outdated ? "Staffing evidence is outdated. Refresh recommendations before continuing."
          : "Generate staffing recommendations first."}</p>
      </div>}
      {ready && !displayedAnalysis && !latestAnalysis?.error && <p role="status">Preparing staffing analysis…</p>}
      {latestAnalysis?.error && <div role="status"><p>Gemma analysis is unavailable.</p>
        <button type="button" onClick={() => {
          analyzed.current.delete(identity); setAutomatic(null); setRetryAnalysis(value => value + 1);
        }}>Retry analysis</button>
      </div>}
    </header>
    <div className="analyst-transcript" role="log" aria-label="Staffing conversation"
      tabIndex={0} ref={transcript} onScroll={event => {
        const { scrollHeight, scrollTop, clientHeight } = event.currentTarget;
        nearBottom.current = scrollHeight - scrollTop - clientHeight <= 48;
      }}>
      {displayedAnalysis && <section className="analyst-latest" aria-label="Latest analysis">
        <div className="analyst-latest-heading">
          <h3>Latest analysis</h3>
          <button type="button" onClick={() => void copy(displayedAnalysis)}>Copy analysis</button>
        </div>
        <p>{displayedAnalysis.summary}</p>{renderDetails(displayedAnalysis, true)}
      </section>}
      {history.map(message => <div key={message.response.message_id}>
        {message.response.continued_from_conversation_id && <p className="analyst-segment-boundary" role="separator"
          aria-label="Conversation continued with context">Conversation continued with context</p>}
        {renderMessage(message)}
      </div>)}
      {latestMessage && proposal && dismissedProposal !== latestMessage.response.message_id && latestMessage.identity === identity &&
        <RefinementProposal key={latestMessage.response.message_id} response={{ ...latestMessage.response, proposal }} criteria={criteria}
          role={results?.staffing_role ?? "Selected role"} disabled={!ready || loading || expired}
          onApply={async confirmed => {
            const applied = await onApply(latestMessage.response, confirmed);
            if (applied) { setThread(null); setReply(null); setHalt(null); }
            return applied;
          }}
          onCancel={() => setDismissedProposal(latestMessage.response.message_id)} />}
      {loading && <p role="status">Gemma is reviewing staffing evidence…</p>}
      {status && <p className="manager-error" role="alert">{status}</p>}
      {storageUnavailable && <div className="analyst-actions">
        <p className="manager-error" role="alert">The conversation service is temporarily unavailable. Your draft is still here. Retry when the service is back.</p>
        <button type="button" disabled={loading || !ready || !draft.trim()} onClick={() => void send(atLimit)}>
          Retry question
        </button>
      </div>}
      {copyStatus && <p role="status">{copyStatus}</p>}
      {expired && <div className="analyst-actions">
        {atLimit && !storageUnavailable && <button type="button" disabled={loading || !ready} onClick={() => void send(true)}>Continue with context</button>}
        <button type="button" disabled={loading} onClick={() => {
          setThread(null); setReply(null); setHalt(null); setStatus(""); setStorageFailure(null); retry.current = null;
        }}>Start fresh</button>
      </div>}
    </div>
    <div className="analyst-footer">
      {ready && <div className="analyst-actions" aria-label="Suggested questions">
        {suggestions.slice(0, 4).map(question => <button type="button" key={question} disabled={loading || expired}
          onClick={() => choose(question)}>{question}</button>)}
      </div>}
      <form className="analyst-composer" onSubmit={event => { event.preventDefault(); void send(); }}>
        {currentReply && <div className="analyst-reply-context">
          <span>Replying to: {currentReply.response.summary}</span>
          <button type="button" disabled={expired} onClick={() => { setReply(null); input.current?.focus(); }}>Clear reply</button>
        </div>}
        <label>Ask about staffing
          <textarea ref={input} rows={2} maxLength={500} value={draft} disabled={!ready || loading || expired}
            onChange={event => setDraft(event.target.value)} />
        </label>
        <button type="submit" className="manager-primary" disabled={!ready || loading || expired || !draft.trim()}>Send</button>
      </form>
    </div>
  </section>;
}
