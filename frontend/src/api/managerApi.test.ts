import { beforeEach, expect, it, vi } from "vitest";
import { authFetch } from "./authFetch";
import { managerApi } from "./managerApi";

vi.mock("./authFetch", () => ({ authFetch: vi.fn() }));
const fetch = vi.mocked(authFetch);
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
beforeEach(() => { fetch.mockReset(); });

it("loads projects only through the existing collection endpoint", async () => {
  fetch.mockResolvedValue(json([]));
  const controller = new AbortController();
  await managerApi.listProjects(controller.signal);
  expect(fetch).toHaveBeenCalledWith("/manager/projects", { signal: controller.signal });
});

it("distinguishes a missing service route from an inaccessible project", async () => {
  fetch.mockResolvedValueOnce(json({ detail: "Not Found" }, 404))
    .mockResolvedValueOnce(json({ detail: "Manager project not found" }, 404))
    .mockResolvedValueOnce(new Response("<html>Not Found</html>", { status: 404 }));
  await expect(managerApi.listProjects()).rejects.toMatchObject({ status: 404, kind: "service_unavailable", message: expect.stringContaining("service is unavailable") });
  await expect(managerApi.listProjects()).rejects.toMatchObject({ status: 404, kind: "project_unavailable", message: expect.stringContaining("no longer have access") });
  await expect(managerApi.listProjects()).rejects.toMatchObject({ kind: "service_unavailable" });
});

it("normalizes validation and conflict messages", async () => {
  fetch.mockResolvedValueOnce(json({ detail: [{ msg: "Location is required" }] }, 422))
    .mockResolvedValueOnce(json({ detail: { code: "project_version_conflict", message: "Reload project" } }, 409));
  await expect(managerApi.listProjects()).rejects.toMatchObject({ status: 422, message: "Location is required" });
  await expect(managerApi.listProjects()).rejects.toMatchObject({ status: 409, kind: "conflict", message: "Reload project" });
});

it("preserves recommendation and analysis paths, fingerprints and abort signal", async () => {
  fetch.mockImplementation(async () => json({}));
  const controller = new AbortController();
  const criteria = { expected_version: 3, staffing_index: 1, required_allocation: 50, limit: 10 };
  await managerApi.recommend(7, criteria, controller.signal);
  await managerApi.analyze(7, { ...criteria, workforce_fingerprint: "a".repeat(64), criteria_fingerprint: "b".repeat(64) }, controller.signal);
  expect(fetch.mock.calls.map(([path]) => path)).toEqual(["/manager/projects/7/recommendations", "/manager/projects/7/recommendations/analysis"]);
  expect(fetch.mock.calls.every(([, options]) => options?.signal === controller.signal)).toBe(true);
  expect(JSON.parse(fetch.mock.calls[1][1]?.body as string)).toMatchObject({ ...criteria, workforce_fingerprint: "a".repeat(64) });
});

it("retains authorization and network errors without retrying", async () => {
  fetch.mockResolvedValueOnce(json({ detail: "Manager access required" },403)).mockRejectedValueOnce(new Error("Network unavailable"));
  await expect(managerApi.listProjects()).rejects.toMatchObject({ status: 403, message: "Manager access required" });
  await expect(managerApi.listProjects()).rejects.toThrow("Network unavailable");
  expect(fetch).toHaveBeenCalledTimes(2);
});

it("normalizes an invalid successful response without exposing parser details", async () => {
  fetch.mockResolvedValue(new Response("<html>wrong service</html>", { status: 200 }));
  await expect(managerApi.listProjects()).rejects.toMatchObject({ kind: "service_unavailable", message: expect.stringContaining("invalid response") });
});
