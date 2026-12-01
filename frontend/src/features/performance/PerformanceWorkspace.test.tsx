import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { authFetch } from "../../api/authFetch";
import PerformanceWorkspace from "./PerformanceWorkspace";

vi.mock("../../api/authFetch", () => ({ authFetch: vi.fn() }));
const request = vi.mocked(authFetch);
const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status });
const legacy = {
  id: 1, track: "employee", period_key: "2026-Q3", period_start: "2026-07-01", period_end: "2026-09-30",
  subject_name: "Employee", project_name: null, status: "DRAFT", mine: true, final_score: null,
  supersedes_id: null, version: 2, discardable: true,
};
const fiscal = { ...legacy, id: 2, period_key: "FY2026-Q3", period_start: "2026-10-01", period_end: "2026-12-31" };
const assigned = { ...fiscal, id: 3, mine: false, status: "SUBMITTED", discardable: false };
let summaries: typeof legacy[];
let changed: boolean;

beforeEach(() => {
  summaries = [legacy, fiscal, assigned];
  changed = false;
  request.mockReset().mockImplementation(async (path) => {
    if (path === "/performance/options") return json({ tracks: [], admin: false });
    if (path === "/performance") return json(summaries);
    if (path === "/performance/2/actions") {
      summaries = changed
        ? [legacy, { ...fiscal, status: "SUBMITTED", version: 3, discardable: false }, assigned]
        : [legacy, assigned];
      return changed ? json({ detail: "This evaluation changed. Reload before continuing." }, 409) : json({ id: 2 });
    }
    if (path === "/performance/1" || path === "/performance/2") {
      const item = summaries.find(summary => summary.id === Number(String(path).split("/").at(-1)));
      return json({ ...item, reviewer_name: "Reviewer", reviewer_authority: "reporting_manager", can_review: false,
        criteria: [], audit: [], self_assessment: null, review: null, response: null, discussion: null, final_decision: null });
    }
    throw new Error("Unexpected request " + path);
  });
});

it("cancels safely and discards another draft without resetting the selected evaluation", async () => {
  const user = userEvent.setup();
  render(<PerformanceWorkspace />);
  await user.click(await screen.findByRole("button", { name: /Employee.*Draft.*#1/ }));
  await screen.findByText("2026-07-01 to 2026-09-30 · Draft");
  const trigger = screen.getByRole("button", { name: "Discard draft #2" });
  await user.click(trigger);
  const dialog = screen.getByRole("dialog", { name: "Discard draft?" });
  expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();
  await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(trigger).toHaveFocus();
  expect(request.mock.calls.some(([path]) => path === "/performance/2/actions")).toBe(false);
  await user.click(trigger);
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Discard draft" }));
  expect(await screen.findByText("Draft discarded.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Employee.*#2/ })).not.toBeInTheDocument();
  expect(screen.getByText("2026-07-01 to 2026-09-30 · Draft")).toBeInTheDocument();
  const requests = request.mock.calls.filter(([path]) => path === "/performance/2/actions");
  expect(requests).toHaveLength(1);
  expect(JSON.parse(String(requests[0][1]?.body))).toEqual({ action: "discard", version: 2 });
});

it("displays a stale-action error and refreshes the changed row and selected evaluation", async () => {
  changed = true;
  const user = userEvent.setup();
  render(<PerformanceWorkspace />);
  await user.click(await screen.findByRole("button", { name: /Employee.*Draft.*#2/ }));
  await screen.findByText("2026-10-01 to 2026-12-31 · Draft");
  await user.click(screen.getByRole("button", { name: "Discard draft #2" }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Discard draft" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("This evaluation changed.");
  await waitFor(() => expect(screen.queryByRole("button", { name: "Discard draft #2" })).not.toBeInTheDocument());
  expect(screen.getByText("2026-10-01 to 2026-12-31 · Submitted")).toBeInTheDocument();
  expect(screen.queryByText("Draft discarded.")).not.toBeInTheDocument();
});
