import { authFetch } from "./authFetch";

export interface Skill { id: number; name: string; category?: string }
export interface SkillNeed { skill_id: number; priority: string; proficiency: string }
export interface RoleSkillNeed extends SkillNeed { minimum_years?: number | null }
export interface PlanningBudget { amount: string; unit: "monthly" | "total"; currency: "PHP" }
export interface PlanningGrades { minimum?: number | null; maximum?: number | null; preferred?: number | null }
export interface StaffingNeed {
  role: string; seniority: string; headcount: number; skills?: RoleSkillNeed[] | null;
  salary_grades?: PlanningGrades | null; budget?: PlanningBudget | null;
}
export interface Period { name: string; start_date: string; end_date: string; importance: string }
export interface ProjectBrief {
  name: string; client_name: string; description: string; start_date: string; end_date: string;
  status: string; work_arrangement: string; location: string;
  skills: SkillNeed[]; staffing: StaffingNeed[]; critical_periods: Period[];
  budget?: PlanningBudget | null;
}
export interface ProjectPayload extends Omit<ProjectBrief, "client_name" | "description" | "location"> {
  client_name: string | null; description: string | null; location: string | null;
}
export interface ManagerProject extends ProjectPayload { id: number; created_by: number; version: number }
export type ManagerSection = "Overview" | "Requirements" | "Staffing" | "Staffing Progress" | "Timeline";
export type RecommendationProject = Pick<ManagerProject, "id" | "version" | "name" | "staffing">;
export interface AnalystCriteria {
  expected_version: number; staffing_index: number; required_allocation: number; limit: number;
  required_certifications?: { title: string; issuer: string }[];
  refinement?: Refinement | null;
}
export interface RefinementSkill { skill_id: number; proficiency: "Beginner" | "Intermediate" | "Advanced" | "Expert"; minimum_years?: number | null }
export interface Refinement {
  required_skills: RefinementSkill[]; preferred_skills: RefinementSkill[];
  preferred_seniority: "Junior" | "Mid-level" | "Senior" | "Lead" | null; fewer_conflicts: boolean;
}
export interface ProposedRefinement { required_allocation: number; refinement: Refinement | null; reset: boolean }
export interface RefinementResult {
  original: RecommendationResults; refined: RecommendationResults; criteria: AnalystCriteria;
  movement: { employee_id: number; display_name: string; original: string; refined: string; added_gaps: string[]; resolved_gaps: string[] }[];
}
export interface ApplyRefinementRequest extends AnalystCriteria {
  conversation_id: string; proposal_id: string; client_request_id: string;
  workforce_fingerprint: string; criteria_fingerprint: string; baseline_allocation: number; baseline_fingerprint: string;
  confirmed: ProposedRefinement;
}
export interface DirectoryEmployee {
  employee_id: number; display_name: string; job_title: string | null; seniority: string | null;
}
export interface InvitationRequest {
  employee_id: number; project_version: number; staffing_index: number;
  role: string; allocation: number; message?: string;
}
export interface Candidate {
  refinement_evidence?: string[];
  employee_id: number; display_name: string; job_title: string | null;
  seniority: string | null; office: string | null; score: number;
  score_components: Record<string, number>;
  matched_skills: { skill_id: number; name: string; required_proficiency: string;
    priority: string; actual_proficiency: string | null; years_experience: number | null;
    minimum_years: number | null; meets_requirement: boolean }[];
  missing_requirements: string[]; scheduling_warnings: string[]; data_quality_flags: string[];
  availability: { minimum_percent: number; average_percent: number; working_days: number;
    approved_leave_days: number; pending_leave_days: number; critical_conflict_days: number };
}
export interface RecommendationResults {
  project_id: number; project_version: number; generated_at: string; staffing_role: string;
  eligible_count: number; near_match_count: number; candidates: Candidate[]; near_matches: Candidate[];
  effective_weights: Record<string, number>; warnings: string[];
  workforce_fingerprint: string; criteria_fingerprint: string;
  algorithm_version: string; required_allocation: number; evaluated_count: number;
}
export interface AnalysisPoint { text: string; evidence_refs: string[] }
export interface AnalystTurn {
  conversation_id: string; client_turn_id: string; message_id: string;
  continued_from_conversation_id?: string | null;
  project_id: number; project_version: number; workforce_fingerprint: string; criteria_fingerprint: string;
  status: "answered" | "clarification" | "unsupported" | "unavailable" | "proposal";
  summary: string; details: string[]; suggested_next_steps: string[]; scenario_allocation: number | null;
  proposal?: ProposedRefinement | null; skill_labels?: Record<string, string>;
}
export interface AnalystTurnRequest extends AnalystCriteria {
  question: string; client_turn_id: string; conversation_id?: string; reply_to_message_id?: string;
  workforce_fingerprint: string; criteria_fingerprint: string;
  automatic?: boolean; baseline_allocation?: number; continue_at_limit?: boolean;
}
export interface AnalysisResponse {
  project_id: number; project_version: number; workforce_fingerprint: string; criteria_fingerprint: string;
  status: "available" | "unavailable"; latency_ms: number; message: string | null;
  model: string;
  analysis: { overall_assessment: AnalysisPoint;
    candidate_insights: { candidate_id: string; employee_id: number; strengths: AnalysisPoint[]; cautions: AnalysisPoint[] }[];
    staffing_gaps: AnalysisPoint[]; clarification_questions: AnalysisPoint[] } | null;
}
export class ManagerApiError extends Error {
  readonly status: number;
  readonly kind: "service_unavailable" | "project_unavailable" | "conflict" | "request";
  readonly issues: { loc?: (string | number)[]; msg: string }[];
  constructor(message: string, status: number, kind: ManagerApiError["kind"] = "request",
    issues: ManagerApiError["issues"] = [], readonlyCode?: string) {
    super(message); this.name = "ManagerApiError"; this.status = status; this.kind = kind;
    this.issues = issues;
    this.code = readonlyCode;
  }
  readonly code?: string;
}
async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await authFetch(path, options);
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    if (response.status === 404) {
      if (typeof detail !== "string" || !detail.toLowerCase().includes("project")) throw new ManagerApiError("This Manager service is unavailable. Please retry or contact your administrator.", 404, "service_unavailable");
      throw new ManagerApiError("This project is unavailable or you no longer have access.", 404, "project_unavailable");
    }
    const issues = Array.isArray(detail) ? detail.filter(item => item && typeof item.msg === "string") : [];
    const message = typeof detail === "string" ? detail : issues.length
      ? issues.map(item => item.msg).join(". ") : typeof detail?.message === "string" ? detail.message
        : `Request failed (HTTP ${response.status}). Please try again.`;
    throw new ManagerApiError(message, response.status, response.status === 409 ? "conflict" : "request",
      issues, typeof detail?.code === "string" ? detail.code : undefined);
  }
  try { return await response.json() as T; }
  catch { throw new ManagerApiError("This Manager service returned an invalid response. Please retry or contact your administrator.", response.status, "service_unavailable"); }
}
const jsonRequest = (method: string, body: unknown, signal?: AbortSignal): RequestInit => ({
  method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal,
});
export interface CalendarAssignment {
  assignment_id: number; employee_name: string; role: string; allocation_percent: number | null;
  status: string; scheduled_start: string | null; scheduled_end: string | null; effective_end: string | null;
  visible_start: string | null; visible_end: string | null; interval_note: string | null;
  evidence?: "verified" | "scheduled" | "partial" | "unknown";
}
export interface StaffingCalendar {
  project_id: number; project_start: string | null; project_end: string | null;
  start: string; end: string; timezone: string; as_of: string; assignments: CalendarAssignment[];
}
export type CapacityGranularity = "day" | "week" | "month";
export interface CapacityBucket {
  start: string; end: string; working_days: number; unknown_days: number;
  average_remaining: number | null; minimum_remaining: number | null;
  average_committed: number | null; average_other_committed: number | null;
  approved_days: number; pending_days: number;
}
export interface CapacityEmployee {
  employee_id: number; employee_name: string; job_title: string | null; buckets: CapacityBucket[];
  assignments?: { project_name: string; role: string; start: string; end: string; allocation: number }[];
  warnings?: string[];
}
export interface WorkforceCalendar {
  employees: CapacityEmployee[]; next_cursor: number | null; page_buckets: CapacityBucket[];
  start: string; end: string; timezone: string; as_of: string;
}
export interface WorkforceAnalytics {
  start: string; end: string; timezone: string; as_of: string; roster_count: number;
  without_recorded_skills: number;
  skills: { skill: string; employees: number }[];
  certification: { within_recorded_dates: number; uncertain: number; no_records: number };
  summary: Pick<CapacityBucket, "working_days" | "average_committed" | "average_remaining">;
  capacity: Omit<CapacityBucket, "average_other_committed">[];
  demand_available: boolean; supply_available: boolean; incomplete_plans: number;
  demand: { skill: string; planned_positions: number; available_holders: number | null; unverified_holders: number | null }[];
}
export const managerApi = {
  workforceAnalytics: (start: string, end: string, projectId: string, signal: AbortSignal) =>
    request<WorkforceAnalytics>(`/manager/workforce-analytics?${new URLSearchParams({
      start, end, ...(projectId && { project_id: projectId }),
    })}`, { signal }),
  workforceCalendar: (params: URLSearchParams, signal: AbortSignal) =>
    request<WorkforceCalendar>(`/manager/workforce-calendar?${params}`, { signal }),
  staffingCalendar: (id: number, start: string, end: string, signal: AbortSignal) =>
    request<StaffingCalendar>(`/manager/projects/${id}/staffing-calendar?${new URLSearchParams({ start, end })}`, { signal }),
  searchEmployees: (name: string, signal?: AbortSignal) =>
    request<DirectoryEmployee[]>(`/manager/employees?${new URLSearchParams({ q: name })}`, { signal }),
  createInvitation: (projectId: number, payload: InvitationRequest) =>
    request<{ id: number; status: "PENDING"; invited_at: string }>(
      `/manager/projects/${projectId}/invitations`, jsonRequest("POST", payload)),
  applyRefinement: (id: number, payload: ApplyRefinementRequest, signal?: AbortSignal) =>
    request<RefinementResult>(`/manager/projects/${id}/recommendations/refinements`, jsonRequest("POST", payload, signal)),
  analystTurn: (id: number, payload: AnalystTurnRequest, signal?: AbortSignal) =>
    request<AnalystTurn>(`/manager/projects/${id}/analyst/turns`, jsonRequest("POST", payload, signal)),
  listProjects: (signal?: AbortSignal) => request<ManagerProject[]>("/manager/projects", { signal }),
  listSkills: (signal?: AbortSignal) => request<Skill[]>("/skills", { signal }),
  createProject: (payload: ProjectPayload) => request<ManagerProject>("/manager/projects", jsonRequest("POST", payload)),
  updateProject: (id: number, payload: ProjectPayload & { version: number }) => request<ManagerProject>(`/manager/projects/${id}`, jsonRequest("PUT", payload)),
  recommend: (id: number, criteria: AnalystCriteria, signal?: AbortSignal) => request<RecommendationResults>(`/manager/projects/${id}/recommendations`, jsonRequest("POST", criteria, signal)),
  analyze: (id: number, criteria: AnalystCriteria & { workforce_fingerprint: string; criteria_fingerprint: string }, signal?: AbortSignal) =>
    request<AnalysisResponse>(`/manager/projects/${id}/recommendations/analysis`, jsonRequest("POST", criteria, signal)),
};
