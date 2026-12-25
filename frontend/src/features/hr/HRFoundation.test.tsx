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

it("keeps the profile read-only and orders visible history without showing correction evidence", async () => {
  const user = userEvent.setup();
  fetchHr.mockImplementation(async path => {
    if (path === "/hr/organization") return json({ departments: [], titles: [] });
    if (path.endsWith("/employment")) return json({as_of:"2026-12-20",status:"active",historical_corrections_available:true});
    if (path.endsWith("/onboarding")) return json({account_status:"no_account"});
    if (path.includes("kind=events")) return json({records:[{operation:"commenced",effective_on:"2026-12-01"}]});
    if (path.includes("kind=historical_corrections")) return json({records:[
      {kind:"classification",recorded_at:"2026-12-05T03:00:00Z",reason:"Restricted audit evidence"},
    ]});
    if (path.includes("/history")) return json({records:[]});
    return json(record);
  });
  open("record&id=4");
  await screen.findByText("Employment started");
  expect(screen.queryByRole("button", {name:"Save organization details"})).not.toBeInTheDocument();
  await user.click(screen.getByRole("button",{name:"History"}));
  await screen.findByText("Corrected");
  expect(screen.getAllByRole("listitem")[0]).toHaveTextContent("classification correction");
  expect(screen.queryByText("Restricted audit evidence")).not.toBeInTheDocument();
});

it("filters classification work by responsibility and authorized department", async () => {
  const user = userEvent.setup();
  fetchHr.mockImplementation(async path => {
    if (path === "/hr/organization") return json({departments:[{id:2,name:"Operations"}],titles:[]});
    return json({records:path.includes("view=mine") && path.includes("department_id=2") ? [{
      id:12, personnel_id:4, mine:true, display_name:"Sample employee", status:"pending",
      classification:"REGULAR", effective_on:"2026-12-23",
    }] : [],next_cursor:null});
  });
  open("requests&type=classification");
  await user.selectOptions(await screen.findByLabelText("Responsibility"), "mine");
  await user.selectOptions(screen.getByLabelText("Department"), "2");
  expect(await screen.findByRole("link",{name:"Sample employee"})).toHaveAttribute("href","/hr?section=employment&id=4");
  expect(screen.getByText(/Submitted by me · pending/)).toBeInTheDocument();
});

it("shows the issued employee number on personnel detail without replacing the intake reference", async () => {
  fetchHr.mockImplementation(async path => path === "/hr/organization"
    ? json({ departments: [], titles: [] })
    : json({ ...record, employee_number: "EMP-000014", placement_managed: true }));
  open("record&id=4");
  expect(await screen.findByText("EMP-000014")).toBeInTheDocument();
  expect(screen.getByText("Employee number")).toBeInTheDocument();
  expect(screen.getByText(record.intake_reference)).toBeInTheDocument();
});

it("submits an optional mononym at intake without changing the display name", async () => {
  fetchHr.mockImplementation(async (path, options) => {
    if (path === "/hr/organization") return json({ departments: [{ id: 2, name: "Operations" }], titles: [] });
    if (options?.method === "POST") return json(record, 201);
    if (path.includes("/units")) return json({ records: [], next_cursor: null });
    return json(record);
  });
  const user = userEvent.setup();
  open("new");
  await user.type(await screen.findByLabelText("Full name", { exact: true }), "Work Name");
  await user.selectOptions(screen.getByLabelText("Department"), "2");
  await user.click(screen.getByText("Add official legal identity"));
  await user.type(screen.getByLabelText("Full legal name"), "李");
  await user.click(screen.getByRole("button", { name: "Create record" }));
  await screen.findByText("Pre-employment record created.");
  const request = fetchHr.mock.calls.find(([, options]) => options?.method === "POST");
  expect(JSON.parse(String(request?.[1]?.body))).toMatchObject({
    prospect_name: "Work Name",
    official_identity: { full_legal_name: "李", given_name: null, family_name: null },
  });
});

it("reloads official identity after a conflict and submits no automatic retry", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  let updated = false;
  fetchHr.mockImplementation(async (path, options) => {
    if (path === "/hr/organization") return json({ departments: [], titles: [] });
    if (path.includes("/units")) return json({ records: [], next_cursor: null });
    if (path.endsWith("/official-identity")) {
      if (options?.method === "PUT") {
        expect(JSON.parse(String(options.body)).version).toBe(1);
        updated = true;
        return json({ detail: "Record changed. Reload and try again." }, 409);
      }
      const current = { id: updated ? 3 : 2, full_legal_name: updated ? "New verified facts" : "Original name",
        recorded_by: 1, recorded_at: "2026-12-08T00:00:00Z" };
      return json({ version: updated ? 2 : 1, current, revisions: [current], evidence: null, next_cursor: null });
    }
    return json(record);
  });
  try {
    const user = userEvent.setup();
    open("record&id=4");
    await user.click(await screen.findByRole("button", { name: "Official identity" }));
    await user.click(await screen.findByText("Edit legal name"));
    const fullName = await screen.findByLabelText("Full legal name");
    await user.clear(fullName);
    await user.type(fullName, "My change");
    await user.click(screen.getByRole("button", { name: "Save official identity" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Record changed");
    await user.click(await screen.findByText("Edit legal name"));
    expect(await screen.findByDisplayValue("New verified facts")).toBeInTheDocument();
    expect(fetchHr.mock.calls.filter(([, options]) => options?.method === "PUT")).toHaveLength(1);
  } finally {
    vi.restoreAllMocks();
  }
});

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

it("restores submitted directory filters and page after visiting a personnel record", async () => {
  fetchHr.mockImplementation(async path => {
    if (path === "/hr/organization") return json({ departments: [{ id: 2, name: "Operations" }], titles: [] });
    if (path.startsWith("/hr/personnel?")) return json({ records: [record], next_cursor: path.includes("cursor=4") ? null : 4 });
    return json({ ...record, placement_managed: true });
  });
  const user = userEvent.setup();
  open("personnel");
  await user.selectOptions(await screen.findByLabelText("Filter by department"), "2");
  await user.selectOptions(screen.getByLabelText("Account status"), "false");
  await user.type(screen.getByLabelText("Search personnel"), "Fictional");
  await user.click(screen.getByRole("button", { name: "Search" }));
  await user.click(await screen.findByRole("button", { name: "Next" }));
  await user.click(await screen.findByRole("link", { name: record.display_name }));
  expect(await screen.findByRole("heading", { name: record.display_name })).toHaveFocus();
  await user.click(screen.getByRole("link", { name: "Back to personnel directory" }));
  expect(await screen.findByRole("button", { name: "Previous" })).toBeEnabled();
  expect(screen.getByLabelText("Search personnel")).toHaveValue("Fictional");
  expect(screen.getByLabelText("Filter by department")).toHaveValue("2");
  expect(screen.getByLabelText("Account status")).toHaveValue("false");
  expect(fetchHr.mock.calls.filter(([path]) => path.includes("q=Fictional&cursor=4")).length).toBeGreaterThan(1);
});

it("discards a page cursor when the formerly authorized department is no longer available", async () => {
  let available = true;
  fetchHr.mockImplementation(async path => {
    if (path === "/hr/organization") return json({
      departments: available ? [{ id: 2, name: "Operations" }] : [], titles: [],
    });
    if (path.startsWith("/hr/personnel?")) return json({
      records: available ? [record] : [], next_cursor: available && !path.includes("cursor=4") ? 4 : null,
    });
    return available ? json(record) : json({ detail: "Record not found." }, 404);
  });
  const user = userEvent.setup();
  open("personnel");
  await user.selectOptions(await screen.findByLabelText("Filter by department"), "2");
  await user.click(await screen.findByRole("button", { name: "Next" }));
  available = false;
  await user.click(await screen.findByRole("link", { name: record.display_name }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Record not found.");
  expect(screen.queryByRole("button", { name: "Onboarding" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("link", { name: "Back to personnel directory" }));
  expect(await screen.findByRole("button", { name: "Previous" })).toBeDisabled();
  expect(screen.getByLabelText("Filter by department")).toHaveValue("");
  expect(screen.queryByRole("link", { name: record.display_name })).not.toBeInTheDocument();
});

it("shows authorized employment history during an organization outage and retries the catalog separately", async () => {
  let catalogAvailable = false;
  fetchHr.mockImplementation(async path => {
    if (path === "/hr/organization") return catalogAvailable
      ? json({ departments: [{ id: 2, name: "Operations" }], titles: [] })
      : json({ detail: "Organization temporarily unavailable." }, 503);
    if (path.includes("/history")) {
      return json({ records: [{ id: 1, starts_on: "2026-12-01" }], next_cursor: null });
    }
    if (path.endsWith("/employment")) return json({ version: "v1", status: "active", as_of: "2026-12-07" });
    return json(record);
  });
  const user = userEvent.setup();
  open("record&id=4");
  expect(await screen.findByRole("heading", { name: record.display_name })).toBeInTheDocument();
  await user.click(screen.getByRole("link", { name: "Manage employment" }));
  expect(await screen.findByText("Start 2026-12-01")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Change department or position" })).not.toBeInTheDocument();
  catalogAvailable = true;
  await user.click(screen.getByRole("button", { name: "Retry organization" }));
  expect(await screen.findByRole("button", { name: "Change department or position" })).toBeInTheDocument();
  expect(screen.getByText("Start 2026-12-01")).toBeInTheDocument();
});

it("ignores a late directory response after a newer search returns", async () => {
  let release!: (response: Response) => void;
  fetchHr.mockImplementation(path => {
    if (path === "/hr/organization") return Promise.resolve(json({ departments: [], titles: [] }));
    if (path.includes("q=New")) return Promise.resolve(json({ records: [], next_cursor: null }));
    return new Promise(resolve => { release = resolve; });
  });
  const user = userEvent.setup();
  open("personnel");
  await user.type(screen.getByLabelText("Search personnel"), "New");
  await user.click(screen.getByRole("button", { name: "Search" }));
  expect(await screen.findByText(/no personnel records/i)).toBeInTheDocument();
  await act(async () => release(json({ records: [record], next_cursor: null })));
  expect(screen.queryByRole("link", { name: record.display_name })).not.toBeInTheDocument();
});

it("opens historical exception context and focuses the personnel heading without submitting a mutation", async () => {
  fetchHr.mockImplementation(async path => {
    if (path === "/hr/reconciliation-exceptions") return json({
      records: [{ personnel_id: 4, display_name: record.display_name, kind: "history_corrected",
        acknowledged: false, version: "reviewed" }], next: null,
    });
    if (path === "/hr/organization") return json({ departments: [], titles: [] });
    if (path.includes("/history")) return json({ records: [], next_cursor: null });
    if (path.endsWith("/employment")) return json({
      version: "v1", status: "active", as_of: "2026-12-07", historical_corrections_available: true,
    });
    return json(record);
  });
  const user = userEvent.setup();
  open("exceptions");
  const link = await screen.findByRole("link", { name: record.display_name });
  expect(link).toHaveAccessibleDescription("Historical correction needs review");
  link.focus();
  await user.keyboard("{Enter}");
  expect(await screen.findByRole("heading", { name: record.display_name })).toHaveFocus();
  expect(await screen.findByLabelText("History view")).toHaveValue("historical_corrections");
  expect(screen.getByRole("link", { name: "Back to reconciliation exceptions" })).toBeInTheDocument();
  expect(fetchHr.mock.calls.some(([, options]) => options?.method === "POST")).toBe(false);
});

it("clears a pending exception acknowledgement after a conflict and loads the current queue", async () => {
  let stale = false;
  fetchHr.mockImplementation(async (_path, options) => {
    if (options?.method === "POST") {
      expect(JSON.parse(String(options.body))).toEqual({ version: "reviewed", reason: "Checked history" });
      stale = true;
      return json({ detail: "The current exception has already been acknowledged." }, 409);
    }
    return json({
      records: [{ personnel_id: 4, display_name: record.display_name, kind: "history_corrected",
        acknowledged: stale, version: stale ? "current" : "reviewed" }], next: null,
    });
  });
  const user = userEvent.setup();
  open("exceptions");
  await user.click(await screen.findByRole("button", { name: "Record review" }));
  expect(screen.getByRole("heading", { name: /Historical correction needs review/ })).toHaveFocus();
  await user.type(screen.getByLabelText("Review note"), "Checked history");
  await user.click(screen.getByRole("button", { name: "Save review" }));
  expect(await screen.findByText("Review recorded", { exact: true })).toBeInTheDocument();
  expect(screen.queryByLabelText("Review note")).not.toBeInTheDocument();
  expect(fetchHr.mock.calls.filter(([, options]) => options?.method === "POST")).toHaveLength(1);
});

it("returns to the first authorized page when the restored cursor no longer has results", async () => {
  fetchHr.mockImplementation(async path => {
    if (path === "/hr/organization") return json({ departments: [], titles: [] });
    return json({ records: path.includes("cursor=4") ? [] : [record], next_cursor: null });
  });
  render(<MemoryRouter initialEntries={[{ pathname: "/hr", search: "?section=personnel",
    state: { query: "Fictional", department: "", status: "", cursors: [0, 4] } }]}><Workspace /></MemoryRouter>);
  expect(await screen.findByRole("link", { name: record.display_name })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
  expect(screen.getByLabelText("Search personnel")).toHaveValue("Fictional");
});

it("keeps review previews scoped and avoids claiming a partially read queue is clear", async () => {
  fetchHr.mockImplementation(async path => {
    if (path === "/hr/organization") return json({ departments: [], titles: [] });
    if (path === "/hr/reconciliation-exceptions") return json({
      records: [{ display_name: "Reviewed person", acknowledged: true }],
      next: { cursor: 9, after_kind: "history_corrected" },
    });
    if (path === "/hr/classification-requests?status=pending&view=review") {
      return json({ records: [{ display_name: "Review candidate" }], next_cursor: null });
    }
    if (path === "/hr/personnel?limit=5") return json({
      records: [{ ...record, employment_status: "scheduled" }], next_cursor: 8,
    });
    return json({ records: [], next_cursor: null });
  });
  open("overview");
  expect(await screen.findByText("Review candidate")).toBeInTheDocument();
  expect(screen.getByText("See more requests")).toBeInTheDocument();
  expect(screen.queryByText("Reviewed person")).toBeNull();
  expect(screen.getByRole("link", { name: "Classification approvals" }))
    .toHaveAttribute("href", "/hr?section=requests&type=classification&view=review");
  expect(screen.getAllByRole("link", { name: record.display_name }).map(link => link.getAttribute("href")))
    .toContain("/hr?section=employment&id=4");
});
