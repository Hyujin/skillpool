export const apiOrigin = 'http://127.0.0.1:8000';
const allowedReads = new Set(['/auth/me', '/manager/projects', '/skills', '/skills/me', '/certifications/me', '/projects/me']);

export function isLiveRead(method, url) {
  const parsed = new URL(url);
  return method === 'GET' && parsed.origin === apiOrigin && !parsed.username && !parsed.password
    && !parsed.search && allowedReads.has(parsed.pathname);
}

export function localFrontend(value) {
  const url = new URL(value);
  if (url.protocol !== 'http:' || !['localhost', '127.0.0.1'].includes(url.hostname)
    || url.username || url.password || url.pathname !== '/' || url.search || url.hash || url.origin === apiOrigin) {
    throw new Error('Screenshot frontend must be an HTTP loopback origin, distinct from the API.');
  }
  return url.origin;
}

export function projectForScreenshot(project, index = 0) {
  // Retain planning structure while replacing all free-form identifying text.
  return { id: project.id, version: project.version, created_by: project.created_by,
    name: `Demo project ${String(index + 1).padStart(2, '0')}`, client_name: 'Fictional demo client',
    description: 'Read-only demo planning data. Identifying project text is omitted from screenshots.',
    start_date: project.start_date, end_date: project.end_date, status: project.status,
    work_arrangement: project.work_arrangement, location: project.location ? 'Demo office' : null,
    skills: (project.skills ?? []).map(({ skill_id, priority, proficiency }) => ({ skill_id, priority, proficiency })),
    staffing: (project.staffing ?? []).map(({ seniority, headcount }, i) => ({ role: `Planning role ${i + 1}`, seniority, headcount })),
    critical_periods: (project.critical_periods ?? []).map(({ start_date, end_date, importance }, i) => ({
      name: `Milestone ${i + 1}`, start_date, end_date, importance,
    })),
  };
}

export function sanitizeLive(path, data, employeeId) {
  if (path === '/auth/me') {
    if (data.id !== employeeId || data.email !== 'demo.employee001@example.com') throw new Error('Unexpected live identity');
    return { id: data.id, full_name: 'Demo Manager', email: 'demo.user@example.invalid', role: data.role, is_active: data.is_active };
  }
  if (path === '/manager/projects') return data.filter(p => p.name.startsWith('[DEMO:v1]')).map(projectForScreenshot);
  if (path === '/skills') return data.map(({ id, name, category }) => ({ id, name, category }));
  if (path === '/skills/me') return data.map(({ id, skill_id, name, category, proficiency, years_experience }) => ({ id, skill_id, name, category, proficiency, years_experience }));
  if (path === '/certifications/me') return data.filter(c => c.title.startsWith('DEMO - ')).map((c, i) => ({
    id: c.id, employee_id: employeeId, title: `Fictional demo certification ${i + 1}`, issuing_organization: 'Demo certification issuer',
    issue_date: c.issue_date, expiration_date: c.expiration_date, credential_id: null, credential_url: null, created_at: c.created_at,
  }));
  if (path === '/projects/me') return data.filter(p => p.name.startsWith('[DEMO:v1]')).map((p, i) => ({
    id: p.id, project_id: p.project_id, name: `Demo experience ${i + 1}`, client_name: 'Fictional demo client',
    description: 'Fictional demo project experience.', source: p.source, created_by: p.created_by,
    start_date: p.start_date, end_date: p.end_date, created_at: p.created_at, role: 'Demo delivery role',
    responsibilities: 'Fictional delivery responsibilities.', assigned_at: p.assigned_at, assignment_id: p.assignment_id,
  }));
  throw new Error('Unapproved live response');
}
