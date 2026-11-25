import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import type { Candidate } from "../api/managerApi";
import CandidateComparison from "./CandidateComparison";

const python: Candidate["matched_skills"][number] = {
  skill_id: 1, name: "Python", priority: "mandatory", required_proficiency: "Advanced",
  actual_proficiency: "Expert", years_experience: 2, minimum_years: 2, meets_requirement: true,
};

const candidate: Candidate = {
  employee_id: 4, display_name: "Fictional Employee", job_title: "Engineer", seniority: "Senior", office: "Taguig",
  score: 90, score_components: { skills: 1, experience: .75 },
  matched_skills: [python], missing_requirements: [], scheduling_warnings: [], data_quality_flags: [],
  availability: { minimum_percent: 50, average_percent: 75, working_days: 20, approved_leave_days: 0, pending_leave_days: 1, critical_conflict_days: 0 },
};

it("preserves recommendation ordering and shows the essential candidate information", () => {
  render(<CandidateComparison candidates={[candidate, { ...candidate, employee_id: 5, display_name: "Higher score", score: 99 }]} classification="eligible" />);
  const list = screen.getByRole("list", { name: "Eligible candidate rankings" });
  expect(within(list).getAllByRole("heading", { level: 4 }).map(h => h.textContent)).toEqual(["Fictional Employee", "Higher score"]);
  for (const label of ["Engineer · Senior", "50% minimum", "Eligible", "Python · 2 yrs"]) {
    expect(screen.getAllByText(label).filter(node => node.closest(".candidate-summary-grid"))).toHaveLength(2);
  }
  expect(screen.getByText("90.0/100")).toBeVisible();
  expect(screen.queryByText("Taguig")).not.toBeInTheDocument();
});

it("groups missing skills and shows recorded experience shortfalls in context", async () => {
  const skills = [
    { ...python, name: "Java", years_experience: 1, minimum_years: 3, meets_requirement: false },
    ...["Vue.js", "CSS"].map((name, index) => ({
      ...python, name, skill_id: index + 2, actual_proficiency: null, years_experience: null, meets_requirement: false,
    })),
  ];
  render(<CandidateComparison candidates={[{
    ...candidate, matched_skills: skills, data_quality_flags: ["Experience unverified"],
    missing_requirements: skills.map(skill => `Mandatory skill gap: ${skill.name} (${skill.required_proficiency})`),
  }]} classification="near" />);

  expect(screen.getByText("Not eligible")).toBeVisible();
  expect(screen.getByText("Missing skills:").parentElement).toHaveTextContent("Missing skills: Vue.js · CSS");
  expect(screen.getAllByText("Java · 1/3 yrs")[0]).toBeVisible();
  expect(screen.queryByText(/Mandatory skill gap|data-quality warning/i)).not.toBeInTheDocument();

  await userEvent.click(screen.getByText("View evidence", { exact: false }));
  expect(screen.getByText("Recorded:").parentElement).toHaveTextContent("Java · 1/3 yrs");
  expect(screen.getByText("Missing:").parentElement).toHaveTextContent("Vue.js · CSS");
  expect(screen.getByText("Experience unverified")).not.toBeVisible();
  await userEvent.click(screen.getByText("Additional details"));
  expect(screen.getByText("Experience unverified")).toBeVisible();
  expect(screen.getByRole("heading", { name: "Score breakdown" })).toBeVisible();
});

it("keeps unmet preferences out of the required skills summary", async () => {
  render(<CandidateComparison candidates={[{
    ...candidate, matched_skills: [python, {
      ...python, skill_id: 2, name: "Pinia", priority: "secondary",
      actual_proficiency: null, years_experience: null, meets_requirement: false,
    }],
  }]} classification="eligible" />);
  expect(screen.queryByText("Missing skills:")).not.toBeInTheDocument();
  expect(screen.getByText("Pinia")).not.toBeVisible();
  await userEvent.click(screen.getByText("View evidence", { exact: false }));
  await userEvent.click(screen.getByText("Additional details"));
  expect(screen.getByText("Pinia").parentElement).toHaveTextContent("Preference not met");
});

it("shows capacity and nonzero scheduling events without duplicating warnings", async () => {
  render(<CandidateComparison candidates={[{
    ...candidate, scheduling_warnings: ["Pending unavailability may affect 1 working days", "Overlapping assignments"],
  }]} classification="eligible" />);
  await userEvent.click(screen.getByText("View evidence", { exact: false }));
  expect(screen.getByText("50% minimum capacity · 75% average")).toBeVisible();
  expect(screen.getByText("1 day of pending leave")).toBeVisible();
  expect(screen.getByText("Overlapping assignments")).toBeVisible();
  expect(screen.queryByText(/0 days|Pending unavailability/)).not.toBeInTheDocument();
});

it("distinguishes unknown capacity from a measured zero", async () => {
  render(<CandidateComparison candidates={[
    { ...candidate, availability: { ...candidate.availability, working_days: 0, minimum_percent: 0, average_percent: 0 }, matched_skills: [] },
    { ...candidate, employee_id: 5, score: 0, availability: { ...candidate.availability, minimum_percent: 0, average_percent: 0 },
      matched_skills: [{ ...python, years_experience: 0, minimum_years: null }] },
  ]} classification="near" />);
  expect(screen.getAllByText("Capacity unknown")[0]).toBeVisible();
  expect(screen.getByText("0% minimum")).toBeVisible();
  expect(screen.getByText("0.0/100")).toBeVisible();
  expect(screen.getAllByText("Python · 0 yrs")[0]).toBeVisible();
  expect(screen.queryByText(/0% average/)).not.toBeInTheDocument();
});

it("provides independent keyboard-accessible evidence disclosures", async () => {
  const user = userEvent.setup();
  render(<CandidateComparison candidates={[candidate, { ...candidate, employee_id: 5, display_name: "Other Employee" }]} classification="eligible" />);
  const disclosures = screen.getAllByText("View evidence", { exact: false });
  await user.tab();
  expect(disclosures[0]).toHaveFocus();
  await user.click(disclosures[0]);
  expect(screen.getAllByText("Recorded:")[0]).toBeVisible();
  expect(screen.getAllByText("Recorded:")[1]).not.toBeVisible();
});
