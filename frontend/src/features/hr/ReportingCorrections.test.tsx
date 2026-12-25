import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { authFetch } from "../../api/authFetch";
import ReportingCorrections from "./ReportingCorrections";

vi.mock("../../api/authFetch", () => ({ authFetch: vi.fn() }));
const api = vi.mocked(authFetch);
const interval = { starts_on: "2026-01-01", ends_before: "2026-02-01", subject: "Test subject" };
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const show = () => render(<MemoryRouter><ReportingCorrections home="/dashboard" /></MemoryRouter>);
afterEach(() => { api.mockReset(); vi.restoreAllMocks(); });

it("limits decisions to eligible HR and explains stale, rejected and withdrawn requests", async () => {
  api.mockResolvedValue(json({ history: [], reviews: [],
    notices: ["pending", "approved", "rejected", "withdrawn", "stale"].map((status, id) => ({
      ...interval, id, status, can_withdraw: id === 0, can_review: false, requested_at: "2026-03-01",
    })),
  }));
  show();
  expect(await screen.findByText(/employment record changed/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Withdraw request" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Approve correction" })).not.toBeInTheDocument();
  for (const status of ["approved", "rejected", "withdrawn", "pending"]) {
    expect(screen.getByRole("heading", { name: new RegExp(status) })).toBeInTheDocument();
  }
});

it("records only the review outcome and shows read-only evaluation indicators", async () => {
  const user = userEvent.setup();
  vi.spyOn(window, "confirm").mockReturnValue(true);
  let resolved = false;
  api.mockImplementation(async (path, options) => {
    if (options?.method === "POST") {
      expect(path).toBe("/reporting-corrections/reviews/7/outcome");
      expect(JSON.parse(String(options.body))).toEqual({ outcome: "No change" });
      resolved = true;
      return json({ status: "reviewed" }, 201);
    }
    return json({ history: [], notices: [], reviews: [
      { ...interval, id: 7, assignment_id: 5, correction_id: 3, can_resolve: true,
        recorded_at: resolved ? "2026-03-10" : null },
      { ...interval, id: 8, evaluation_id: 4, correction_id: 3, can_resolve: false },
    ] });
  });
  show();
  await user.click(await screen.findByRole("button", { name: "Review downstream record" }));
  await user.type(await screen.findByLabelText("Review outcome"), "No change");
  await user.click(screen.getByRole("button", { name: "Record review outcome" }));
  expect(await screen.findByText(/Reviewed · Assignment #5/)).toBeInTheDocument();
  expect(screen.getByText(/Review required · Evaluation #4/)).toBeInTheDocument();
  expect(screen.queryByLabelText("Review outcome")).not.toBeInTheDocument();
});

it("refreshes after a conflicting decision without retrying", async () => {
  const user = userEvent.setup();
  vi.spyOn(window, "confirm").mockReturnValue(true);
  api.mockImplementation(async (_, options) => options?.method === "POST" ?
    json({ detail: { message: "The reviewed record changed." } }, 409) :
    json({ history: [], reviews: [], notices: [{ ...interval, id: 1, requested_at: "2026-03-01",
      can_review: true, version: "version", status: "pending" }] }));
  show();
  await user.click(await screen.findByRole("button", { name: "Review reporting correction" }));
  await user.type(await screen.findByLabelText("Decision note"), "Verified");
  await user.click(screen.getByRole("button", { name: "Approve correction" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("The reviewed record changed.");
  expect(api.mock.calls.filter(([, options]) => options?.method === "POST")).toHaveLength(1);
});

it("loads the selected record and resets pagination when filtering decisions", async () => {
  api.mockResolvedValue(json({ history: [], reviews: [], notices: Array.from({ length: 11 }, (_, id) => ({
    ...interval, id, subject: "Subject " + id, status: id ? "approved" : "pending", requested_at: "2026-03-01",
  })) }));
  render(<MemoryRouter><ReportingCorrections home="/hr" record="3" /></MemoryRouter>);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Next" }));
  expect(api.mock.calls.at(-1)?.[0]).toBe("/reporting-corrections?record_id=3");
  expect(screen.getByText(/Subject 10/)).toBeInTheDocument();
  await user.selectOptions(screen.getByLabelText("Status"), "pending");
  expect(screen.getByText(/Subject 0/)).toBeInTheDocument();
  expect(screen.queryByText(/Subject 10/)).not.toBeInTheDocument();
});

it("clears private history on refresh and ignores a late response after switching records", async () => {
  const page = (record: string) => <MemoryRouter><ReportingCorrections home="/hr" record={record} /></MemoryRouter>;
  const inbox = (subject: string) => json({ history: [], reviews: [], notices: [
    { ...interval, subject, id: 1, status: "pending", requested_at: "2026-03-01" },
  ] });
  let finish!: (response: Response) => void;
  api.mockResolvedValueOnce(inbox("First record"))
    .mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }))
    .mockResolvedValueOnce(inbox("Current record"));
  const { rerender } = render(page("1"));
  expect(await screen.findByText(/First record/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Refresh" }));
  expect(screen.queryByText(/First record/)).not.toBeInTheDocument();
  expect(screen.getByText(/Loading reporting history/)).toBeInTheDocument();
  const signal = api.mock.calls[1][1]?.signal;
  rerender(page("2"));
  expect(signal?.aborted).toBe(true);
  expect(await screen.findByText(/Current record/)).toBeInTheDocument();
  await act(async () => finish(inbox("Private stale response")));
  expect(screen.queryByText(/Private stale response/)).not.toBeInTheDocument();
  expect(screen.getByText(/Current record/)).toBeInTheDocument();
});
