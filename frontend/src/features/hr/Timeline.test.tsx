import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { authFetch } from "../../api/authFetch";
import type { Summary } from "./EmploymentLifecycle";
import Timeline from "./Timeline";

vi.mock("../../api/authFetch", () => ({ authFetch: vi.fn() }));
const api = vi.mocked(authFetch);
afterEach(() => { api.mockReset(); });
const summary: Summary = {
  as_of: "2026-01-02", version: "1", status: "active", episode: null, placement: null,
  identity_verification_status: "verified", account_followup: false, staffing_followup: false,
};
const page = (operation?: string) => Response.json({
  records: operation ? [{ operation, effective_on: "2026-01-01" }] : [], next_cursor: null,
});

it("hides old events on summary changes and discards aborted requests after navigation", async () => {
  let finish!: (response: Response) => void;
  api.mockImplementation(async () => page()).mockResolvedValueOnce(page("commenced"));
  const { rerender } = render(<Timeline path="/1" summary={summary} />);
  expect(await screen.findByText("Employment started")).toBeInTheDocument();
  api.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  rerender(<Timeline path="/1" summary={{ ...summary, version: "2" }} />);
  expect(screen.queryByText("Employment started")).not.toBeInTheDocument();
  expect(screen.getByText(/Loading timeline/)).toBeInTheDocument();
  const signal = api.mock.calls[3][1]?.signal;
  api.mockResolvedValueOnce(page("rehired"));
  rerender(<Timeline path="/2" summary={summary} />);
  expect(signal?.aborted).toBe(true);
  expect(await screen.findByText("Rehired")).toBeInTheDocument();
  await act(async () => finish(page("separated")));
  expect(screen.queryByText("Employment ended")).not.toBeInTheDocument();
  expect(screen.getByText("Rehired")).toBeInTheDocument();
});

it("returns to loading on retry and shows the empty result after recovery", async () => {
  api.mockImplementation(async () => page()).mockResolvedValueOnce(new Response(null, { status: 403 }));
  render(<Timeline path="/1" summary={summary} />);
  let finish!: (response: Response) => void;
  const retry = await screen.findByRole("button", { name: "Retry timeline" });
  api.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  await userEvent.click(retry);
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(screen.getByText(/Loading timeline/)).toBeInTheDocument();
  await act(async () => finish(page()));
  expect(await screen.findByText(/No employment activity/)).toBeInTheDocument();
});
