import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { authFetch } from "../api/authFetch";
import GemmaAnalysis from "./GemmaAnalysis";

vi.mock("../api/authFetch", () => ({ authFetch: vi.fn() }));
const request = vi.mocked(authFetch);
const props = { projectId: 7, criteria: { expected_version: 1, staffing_index: 0, required_allocation: 50, limit: 10 },
  workforceFingerprint: "a".repeat(64), criteriaFingerprint: "b".repeat(64), generatedAt: "2026-11-17T00:00:00Z",
  candidates: [{ employee_id: 4, display_name: "Fictional Employee" }], outdated: false, onStale: vi.fn() };
const point = { text: "Recorded skill meets requirement", evidence_refs: ["C01.skill1"] };
const response = { project_id: 7, project_version: 1, workforce_fingerprint: props.workforceFingerprint,
  criteria_fingerprint: props.criteriaFingerprint, status: "available", latency_ms: 1200, message: null,
  analysis: { overall_assessment: { text: "One eligible employee for two positions", evidence_refs: ["P.coverage"] },
    candidate_insights: [{ candidate_id: "C01", employee_id: 4, strengths: [point], cautions: [{ ...point, text: "Confirm availability" }] }],
    staffing_gaps: [{ text: "One unfilled position", evidence_refs: ["P.gap"] }], clarification_questions: [{ text: "Confirm role skills", evidence_refs: ["P.scope"] }] } };
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
beforeEach(() => { request.mockReset(); props.onStale.mockReset(); });

it("is explicit and displays separate evidence-validated analyst sections", async () => {
  request.mockResolvedValue(json(response));
  render(<GemmaAnalysis {...props} />);
  expect(request).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Analyze with Gemma" }));
  expect(await screen.findByText("Recorded skill meets requirement")).toBeInTheDocument();
  expect(screen.getByText("Fictional Employee")).toBeInTheDocument();
  expect(screen.getByText("One unfilled position")).toBeInTheDocument();
  expect(screen.getByText("Confirm role skills")).toBeInTheDocument();
  const [path, options] = request.mock.calls[0];
  expect(path).toBe("/manager/projects/7/recommendations/analysis");
  expect(JSON.parse(options?.body as string)).toEqual({ ...props.criteria,
    workforce_fingerprint: props.workforceFingerprint, criteria_fingerprint: props.criteriaFingerprint });
});

it("shows loading and disables duplicate inference", async () => {
  request.mockImplementation(() => new Promise(() => {}));
  render(<GemmaAnalysis {...props} />);
  await userEvent.click(screen.getByRole("button", { name: "Analyze with Gemma" }));
  expect(screen.getByRole("status")).toHaveTextContent("pseudonymous shortlist");
  expect(screen.getByRole("button", { name: "Analyzing locally…" })).toBeDisabled();
});

it("supports cancellation and ignores the late response", async () => {
  let finish!: (r: Response) => void;
  request.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  render(<GemmaAnalysis {...props} />);
  await userEvent.click(screen.getByRole("button", { name: "Analyze with Gemma" }));
  await userEvent.click(screen.getByRole("button", { name: "Cancel AI analysis" }));
  await act(async () => finish(json(response)));
  expect(screen.queryByText("Recorded skill meets requirement")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Analyze with Gemma" })).toBeEnabled();
});

it("handles unavailable inference without replacing matching results", async () => {
  request.mockResolvedValue(json({ ...response, status: "unavailable", analysis: null }));
  render(<GemmaAnalysis {...props} />);
  await userEvent.click(screen.getByRole("button", { name: "Analyze with Gemma" }));
  expect(await screen.findByText("AI analysis unavailable.")).toBeInTheDocument();
  expect(props.onStale).not.toHaveBeenCalled();
});

it("handles network and invalid JSON errors with a bounded public message", async () => {
  request.mockRejectedValueOnce(new Error("private raw transport details")).mockResolvedValueOnce(new Response("{"));
  render(<GemmaAnalysis {...props} />);
  await userEvent.click(screen.getByRole("button", { name: "Analyze with Gemma" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("AI analysis unavailable.");
  expect(screen.queryByText(/private raw/)).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Analyze with Gemma" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("AI analysis unavailable.");
});

it("marks workforce conflicts stale and never retries automatically", async () => {
  request.mockResolvedValue(json({},409));
  render(<GemmaAnalysis {...props} />);
  await userEvent.click(screen.getByRole("button", { name: "Analyze with Gemma" }));
  await act(async () => {});
  expect(props.onStale).toHaveBeenCalledTimes(1);
  expect(request).toHaveBeenCalledTimes(1);
});

it("rejects responses with mismatched project/fact identity", async () => {
  request.mockResolvedValue(json({ ...response, workforce_fingerprint: "c".repeat(64) }));
  render(<GemmaAnalysis {...props} />);
  await userEvent.click(screen.getByRole("button", { name: "Analyze with Gemma" }));
  expect(props.onStale).toHaveBeenCalledTimes(1);
  expect(screen.queryByText("Recorded skill meets requirement")).not.toBeInTheDocument();
});

it("ignores late inference after recommendation refresh", async () => {
  let finish!: (r: Response) => void;
  request.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  const view = render(<GemmaAnalysis {...props} />);
  await userEvent.click(screen.getByRole("button", { name: "Analyze with Gemma" }));
  view.rerender(<GemmaAnalysis {...props} generatedAt="2026-11-17T01:00:00Z" />);
  await act(async () => finish(json(response)));
  expect(screen.queryByText("Recorded skill meets requirement")).not.toBeInTheDocument();
});

it("marks completed analysis outdated on project edits", async () => {
  request.mockResolvedValue(json(response));
  const view = render(<GemmaAnalysis {...props} />);
  await userEvent.click(screen.getByRole("button", { name: "Analyze with Gemma" }));
  await screen.findByText("Recorded skill meets requirement");
  view.rerender(<GemmaAnalysis {...props} outdated />);
  expect(screen.getByRole("status")).toHaveTextContent("AI analysis is outdated");
  expect(screen.queryByText("Recorded skill meets requirement")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Analyze with Gemma" })).toBeDisabled();
});
