export const employee = { id: 1, full_name: 'Demo Manager', email: 'demo.user@example.invalid', role: 'manager', is_active: true };
export const catalog = [
  { id: 5, name: 'Python', category: 'Programming' }, { id: 6, name: 'React', category: 'Frontend' },
  { id: 7, name: 'PostgreSQL', category: 'Database' }, { id: 8, name: 'Docker', category: 'Infrastructure' },
  { id: 9, name: 'TypeScript', category: 'Programming' },
];
export const project = { id: 7, version: 1, created_by: 1, name: 'Customer Platform Modernization',
  client_name: 'Fictional Demo Client', description: 'A fictional delivery project for comparing project requirements, workforce capacity, and explainable staffing recommendations.',
  start_date: '2026-12-01', end_date: '2027-03-01', status: 'Planning', work_arrangement: 'Hybrid', location: 'Demo office',
  skills: [{ skill_id: 5, priority: 'mandatory', proficiency: 'Advanced' }, { skill_id: 6, priority: 'secondary', proficiency: 'Intermediate' }],
  staffing: [{ role: 'Platform Engineer', seniority: 'Senior', headcount: 2 }, { role: 'Frontend Engineer', seniority: 'Mid-level', headcount: 1 }],
  critical_periods: [{ name: 'Release readiness', start_date: '2027-02-15', end_date: '2027-02-19', importance: 'critical' }],
};
const skill = { skill_id: 5, name: 'Python', priority: 'mandatory', required_proficiency: 'Advanced', actual_proficiency: 'Expert', years_experience: 5, minimum_years: 3, meets_requirement: true };
const availability = { minimum_percent: 100, average_percent: 100, working_days: 65, approved_leave_days: 0, pending_leave_days: 0, critical_conflict_days: 0 };
const candidate = { employee_id: 101, display_name: 'Demo Candidate 01', job_title: 'Platform Engineer', seniority: 'Senior', office: 'Demo office', score: 93.5,
  score_components: { skills: 100, experience: 90, seniority: 90 }, matched_skills: [skill], missing_requirements: [], scheduling_warnings: [], data_quality_flags: [], availability };
export function recommendations(variant = 'populated') {
  const result = { project_id: 7, project_version: 1, generated_at: '2026-11-17T12:00:00Z', staffing_role: 'Platform Engineer',
    workforce_fingerprint: 'a'.repeat(64), criteria_fingerprint: 'b'.repeat(64), effective_weights: { skills: .6, experience: .25, seniority: .15 },
    eligible_count: 2, near_match_count: 1, evaluated_count: 100, required_allocation: 100, algorithm_version: 'screenshot-fixture', warnings: ['Fictional screenshot data; no assignments are created.'],
    candidates: [candidate, { ...candidate, employee_id: 102, display_name: 'Demo Candidate 02', score: 87, availability: { ...availability, minimum_percent: 75, average_percent: 90 }, scheduling_warnings: ['Pending leave may affect availability.'] }],
    near_matches: [{ ...candidate, employee_id: 103, display_name: 'Demo Candidate 03', score: 74, seniority: 'Mid-level',
      matched_skills: [{ ...skill, actual_proficiency: 'Intermediate', years_experience: 2, meets_requirement: false }],
      missing_requirements: ['Mandatory proficiency shortfall: Python', 'Recorded experience below requirement'], scheduling_warnings: ['Overlapping assignments reduce capacity.'],
      data_quality_flags: ['Experience is self-reported.'], availability: { ...availability, minimum_percent: 25, average_percent: 60, critical_conflict_days: 2 } }],
  };
  if (variant === 'near-only') { result.candidates = []; result.eligible_count = 0; }
  if (variant === 'empty') { result.candidates = []; result.near_matches = []; result.eligible_count = 0; result.near_match_count = 0; }
  if (variant === 'missing') result.near_matches.push({ employee_id: 104, display_name: 'Demo Candidate 04', job_title: null, seniority: null, office: null, score: null,
    score_components: null, matched_skills: null, availability: null, missing_requirements: ['Insufficient recorded skill evidence.'], scheduling_warnings: [], data_quality_flags: ['Workforce data is incomplete.'] });
  if (variant === 'missing') result.near_match_count += 1;
  return result;
}
export const analysis = { project_id: 7, project_version: 1, workforce_fingerprint: 'a'.repeat(64), criteria_fingerprint: 'b'.repeat(64), status: 'available', model: 'gemma3:4b', latency_ms: 1250, message: null,
  analysis: { overall_assessment: { text: 'The fictional shortlist covers the primary skill requirement. Review scheduling cautions before making staffing decisions.', evidence_refs: ['P.coverage'] },
    candidate_insights: [{ candidate_id: 'C01', employee_id: 101, strengths: [{ text: 'Recorded Python proficiency meets the requirement.', evidence_refs: ['C01.skills'] }], cautions: [{ text: 'Confirm availability before assigning work.', evidence_refs: ['C01.capacity'] }] }],
    staffing_gaps: [{ text: 'The near match does not meet the recorded proficiency requirement.', evidence_refs: ['C03.skills'] }],
    clarification_questions: [{ text: 'Can the project accommodate a lower allocation?', evidence_refs: ['P.allocation'] }] },
};
export const skills = catalog.slice(0, 4).map((s, i) => ({ ...s, id: 20 + i, skill_id: s.id, proficiency: i ? 'Advanced' : 'Expert', years_experience: 3 + i }));
export const certifications = [{ id: 10, employee_id: 1, title: 'Fictional Cloud Certification', issuing_organization: 'Demo Learning Institute',
  issue_date: '2025-01-10', expiration_date: '2028-01-10', credential_id: null, credential_url: null, created_at: '2025-01-10T00:00:00Z' }];
export const experience = [{ id: 20, project_id: 20, assignment_id: 30, created_by: 1, name: 'Fictional Internal Platform', client_name: 'Demo Client',
  description: 'Fictional employee-reported experience.', source: 'employee', start_date: '2025-01-01', end_date: '2025-12-31', created_at: '2025-01-01T00:00:00Z',
  role: 'Engineer', responsibilities: 'Developed and tested fictional platform features.', assigned_at: '2025-01-01T00:00:00Z' }];
