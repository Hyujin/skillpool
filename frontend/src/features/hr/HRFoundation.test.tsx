import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useSearchParams } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { authFetch } from "../../api/authFetch";
import HRFoundation from "./HRFoundation";

vi.mock("../../api/authFetch", () => ({ authFetch: vi.fn() }));
const fetchHr = vi.mocked(authFetch);
const record = {
  id: 4, display_name: "Fictional Person", has_account: false, intake_reference: "HR-001",
  department_id: 2, department_name: "Operations", unit_id: null, unit_name: null,
  job_title_id: null, job_title: null, version: 1, employment_episodes: [],
};
function json(value: unknown, status = 200) {
  return new Response(JSON.stringify(value), { status });
}
function Workspace() {
  const [params] = useSearchParams();
  return <HRFoundation section={params.get("section") ?? ""} />;
}
function open(section: string) {
  return render(<MemoryRouter initialEntries={[`/hr?section=${section}`]}><Workspace /></MemoryRouter>);
}
beforeEach(() => { fetchHr.mockReset(); });

it("shows active employment and missing account linkage independently", async () => {
  fetchHr.mockImplementation(async path => path === "/hr/organization"
    ? json({ departments: [], titles: [] })
    : json({ records: [{ ...record, employment_status: "active", has_account: false }], next_cursor: null }));
  open("personnel");
  const row = within(await screen.findByRole("listitem"));
  expect(row.getByText("Active employment", { exact: true })).toBeInTheDocument();
  expect(row.getByText("No account linked", { exact: true })).toBeInTheDocument();
  expect(row.queryByText("Pre-employment", { exact: true })).not.toBeInTheDocument();
});

it("shows loading and the scoped empty state", async () => {
  let finish!: (response: Response) => void;
  fetchHr.mockImplementation(path => path === "/hr/organization"
    ? Promise.resolve(json({ departments: [], titles: [] }))
    : new Promise(resolve => { finish = resolve; }));
  open("personnel");
  expect(screen.getByRole("status")).toHaveTextContent("Loading");
  await act(async () => finish(json({ records: [], next_cursor: null })));
  expect(screen.getByText(/no personnel records/i)).toBeInTheDocument();
});

it("renders directory records and shows errors from detail access", async () => {
  fetchHr.mockImplementation(async path => {
    if (path === "/hr/organization") return json({ departments: [], titles: [] });
    if (path.startsWith("/hr/personnel?")) return json({ records: [record], next_cursor: null });
    return json({ detail: "Record not found." }, 404);
  });
  open("personnel");
  await userEvent.click(await screen.findByRole("link", { name: "Fictional Person" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Record not found.");
});

it("validates intake and displays the server-generated reference after retry", async () => {
  const created = { ...record, intake_reference: "HR-2026-000001" };
  fetchHr.mockImplementation(async (path, options) => {
    if (path === "/hr/organization") return json({ departments: [{ id: 2, name: "Operations" }], titles: [] });
    if (path.startsWith("/hr/organization/units")) return json({ records: [], next_cursor: null });
    if (options?.method === "POST") {
      expect(JSON.parse(String(options.body))).toEqual({
        department_id: 2, prospect_name: "Fictional Person",
        unit_id: null, job_title_id: null,
      });
      return fetchHr.mock.calls.filter(([, opts]) => opts?.method === "POST").length === 1
        ? json({ detail: "Automatic intake references require migration 020." }, 503)
        : json(created, 201);
    }
    return json(created);
  });
  const user = userEvent.setup();
  open("new");
  const create = await screen.findByRole("button", { name: "Create record" });
  await user.click(create);
  expect(fetchHr.mock.calls.some(([, options]) => options?.method === "POST")).toBe(false);
  await user.type(screen.getByLabelText("Full name"), record.display_name);
  expect(screen.queryByRole("textbox", { name: "Intake reference" })).not.toBeInTheDocument();
  await user.selectOptions(screen.getByLabelText("Department"), "2");
  await user.click(create);
  expect(await screen.findByRole("alert")).toHaveTextContent(/requires? migration 020/);
  await user.click(create);
  expect(await screen.findByRole("heading", { name: record.display_name })).toBeInTheDocument();
  expect(screen.getByText("No account linked")).toBeInTheDocument();
  expect(screen.getByText("HR-2026-000001", { exact: true })).toBeInTheDocument();
  expect(screen.getByText("Pre-employment record created.")).toHaveAttribute("role", "status");
});

it("shows a backend denial without rendering personnel", async () => {
  fetchHr.mockImplementation(async () => json({ detail: "Permission denied" }, 403));
  open("personnel");
  expect((await screen.findAllByRole("alert")).every(alert => alert.textContent?.includes("Permission denied"))).toBe(true);
  expect(screen.queryByRole("link", { name: "Fictional Person" })).not.toBeInTheDocument();
});

it("labels scoped dashboard data as a preview and routes to the directory", async () => {
  fetchHr.mockImplementation(async path => path === "/hr/organization"
    ? json({ departments: [{ id: 2, name: "Operations" }], titles: [] })
    : json({ records: path.startsWith("/hr/personnel") ? [record] : [], next_cursor: 4 }));
  open("overview");
  expect(await screen.findByRole("option", { name: "Operations" })).toBeInTheDocument();
  expect(await screen.findByText("More records are available in the directory.")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("link", { name: "Open personnel directory" }));
  expect(await screen.findByRole("heading", { name: "Personnel directory" })).toBeInTheDocument();
});

it("uses scoped filters and paging, and resets the cursor on filter changes", async () => {
  fetchHr.mockImplementation(async path => path === "/hr/organization"
    ? json({ departments: [{ id: 2, name: "Operations" }], titles: [] })
    : json({ records: [record], next_cursor: path.includes("cursor=4") ? null : 4 }));
  const user = userEvent.setup();
  open("personnel");
  await user.click(await screen.findByRole("button", { name: "Next" }));
  await screen.findByRole("link", { name: record.display_name });
  await user.selectOptions(screen.getByLabelText("Filter by department"), "2");
  await user.selectOptions(screen.getByLabelText("Account status"), "false");
  await user.type(screen.getByLabelText("Search personnel"), "Fictional");
  await user.click(screen.getByRole("button", { name: "Search" }));
  expect(fetchHr).toHaveBeenCalledWith("/hr/personnel?q=Fictional&cursor=0&department_id=2&has_account=false",
    expect.objectContaining({ signal: expect.any(AbortSignal) }));
});
