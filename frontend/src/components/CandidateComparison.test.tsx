import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import type { Candidate } from "../api/managerApi";
import CandidateComparison from "./CandidateComparison";

const candidate: Candidate = { employee_id: 4, display_name: "Fictional Employee", job_title: "Engineer", seniority: "Senior", office: "Taguig",
  score: 90, score_components: { skills: 100, experience: 75 },
  matched_skills: [{ skill_id: 1, name: "Python", priority: "mandatory", required_proficiency: "Advanced", actual_proficiency: "Expert", years_experience: 4, minimum_years: 3, meets_requirement: true }],
  missing_requirements: [], scheduling_warnings: [], data_quality_flags: [],
  availability: { minimum_percent: 50, average_percent: 75, working_days: 20, approved_leave_days: 0, pending_leave_days: 1, critical_conflict_days: 0 } };

it("keeps backend ordering even when a later candidate has a higher score", () => {
  render(<CandidateComparison candidates={[candidate, { ...candidate, employee_id: 5, display_name: "Higher score", score: 99 }]} classification="eligible" />);
  const list = screen.getByRole("list", { name: "Eligible candidate rankings" });
  expect(within(list).getAllByRole("heading", { level: 4 }).map(h => h.textContent)).toEqual(["Fictional Employee", "Higher score"]);
  expect(screen.getByLabelText("Recommendation rank 1")).toHaveTextContent("1");
  expect(screen.getAllByText("Minimum available: 50%")).toHaveLength(2);
  expect(screen.getAllByText("Average: 75%")).toHaveLength(2);
  expect(screen.queryByRole("button", { name: /assign/i })).not.toBeInTheDocument();
});

it("keeps near matches separate and highlights supplied gaps and warnings", () => {
  render(<CandidateComparison candidates={[{ ...candidate, matched_skills: [{ ...candidate.matched_skills[0], actual_proficiency: "Beginner", meets_requirement: false }],
    missing_requirements: ["Mandatory skill gap: Python"], scheduling_warnings: ["Overlapping assignments"], data_quality_flags: ["Experience unverified"] }]} classification="near" />);
  expect(screen.getByRole("list", { name: "Near-match rankings" })).toBeInTheDocument();
  expect(screen.getByText("Python: Beginner", { exact: false })).toHaveTextContent("requirement not met");
  expect(screen.getAllByText("Mandatory skill gap: Python")[0]).toBeVisible();
  expect(screen.getByText("1 scheduling warning")).toBeVisible();
  expect(screen.getByText("1 data-quality warning")).toBeVisible();
});

it("shows an unmet preferred skill as a preference on an eligible candidate", async () => {
  render(<CandidateComparison candidates={[{ ...candidate, matched_skills: [{
    ...candidate.matched_skills[0], name: "Pinia", priority: "secondary",
    actual_proficiency: null, meets_requirement: false,
  }] }]} classification="eligible" />);
  expect(screen.getByRole("list", { name: "Eligible candidate rankings" })).toBeVisible();
  expect(screen.getByText("preferred skill gap", { exact: false })).toBeVisible();
  await userEvent.click(screen.getByText("View evidence", { exact: false }));
  expect(screen.getByText("Preference not met")).toBeVisible();
});

it("shows missing scores, capacity, and evidence without inventing zeros or qualifications", async () => {
  const incomplete = { employee_id: 9, display_name: "Sparse Employee", job_title: null, seniority: null, office: null,
    score: null, availability: null, score_components: null, matched_skills: null, missing_requirements: null, scheduling_warnings: null, data_quality_flags: null } as unknown as Candidate;
  render(<CandidateComparison candidates={[incomplete]} classification="near" />);
  expect(screen.getByText("Minimum available: Not recorded")).toBeVisible();
  expect(screen.getByText("Average: Not recorded")).toBeVisible();
  expect(screen.queryByText(/100 technical fit/)).not.toBeInTheDocument();
  expect(screen.queryByText("0%")).not.toBeInTheDocument();
  await userEvent.click(screen.getByText("View evidence", { exact: false }));
  expect(screen.getByText("No score components provided.")).toBeVisible();
  expect(screen.getAllByText("No skill evidence provided.")).toHaveLength(2);
});

it("preserves actual zero values and handles missing individual components", async () => {
  render(<CandidateComparison candidates={[{ ...candidate, score: 0, score_components: { skills: 0, experience: null as unknown as number },
    availability: { ...candidate.availability, minimum_percent: 0, average_percent: 0 },
    matched_skills: [{ ...candidate.matched_skills[0], years_experience: 0, minimum_years: null }] }]} classification="eligible" />);
  expect(screen.getByText("0.0")).toBeVisible();
  expect(screen.getByText("Minimum available: 0%")).toBeVisible();
  await userEvent.click(screen.getByText("View evidence", { exact: false }));
  expect(screen.getByText(/experience: 0 years; required experience: Not recorded/)).toBeVisible();
  const breakdown = screen.getByRole("heading", { name: "Score breakdown" }).parentElement!;
  expect(within(breakdown).getByText("Not recorded")).toBeVisible();
});

it("provides focusable independent evidence disclosures with full skill and warning text", async () => {
  render(<CandidateComparison candidates={[candidate, { ...candidate, employee_id: 5, display_name: "Other Employee" }]} classification="eligible" />);
  const disclosures = screen.getAllByText("View evidence", { exact: false });
  await userEvent.tab();
  expect(disclosures[0]).toHaveFocus();
  expect(screen.getAllByText("Score breakdown")[0]).not.toBeVisible();
  await userEvent.click(disclosures[0]);
  expect(screen.getAllByText("Score breakdown")[0]).toBeVisible();
  expect(screen.getAllByText("Score breakdown")[1]).not.toBeVisible();
  expect(screen.getAllByText("Recorded: Expert; required: Advanced")[0]).toBeVisible();
  await userEvent.click(disclosures[0]);
  expect(screen.getAllByText("Score breakdown")[0]).not.toBeVisible();
});

it("limits skill previews and retains every supplied skill in full evidence", async () => {
  const skills = Array.from({ length: 5 }, (_, i) => ({ ...candidate.matched_skills[0], skill_id: i + 1, name: `Skill ${i + 1}` }));
  render(<CandidateComparison candidates={[{ ...candidate, matched_skills: skills }]} classification="eligible" />);
  expect(screen.getByText("+2 in evidence")).toBeVisible();
  expect(screen.getByText("Skill 5")).not.toBeVisible();
  await userEvent.click(screen.getByText("View evidence", { exact: false }));
  expect(screen.getByText("Skill 5")).toBeVisible();
});
