import assert from 'node:assert/strict';
import test from 'node:test';
import { isLiveRead, localFrontend, sanitizeLive, projectForScreenshot } from './safety.mjs';

test('live firewall permits exact read routes and rejects writes, inference, redirects and sensitive endpoints', () => {
  assert.ok(isLiveRead('GET', 'http://127.0.0.1:8000/manager/projects'));
  for (const method of ['POST', 'PUT', 'PATCH', 'DELETE']) assert.equal(isLiveRead(method, 'http://127.0.0.1:8000/manager/projects'), false);
  for (const path of ['/manager/projects/7/recommendations', '/manager/projects/7/recommendations/analysis', '/employees/me/files', '/employees', '/manager/projects?token=secret']) {
    assert.equal(isLiveRead('GET', `http://127.0.0.1:8000${path}`), false);
  }
  assert.equal(isLiveRead('GET', 'https://example.com/auth/me'), false);
  assert.equal(isLiveRead('GET', 'http://user:secret@127.0.0.1:8000/auth/me'), false);
});

test('frontend target cannot point to external services or carry credentials', () => {
  assert.equal(localFrontend('http://127.0.0.1:5173'), 'http://127.0.0.1:5173');
  for (const target of ['https://example.com', 'http://127.0.0.1:8000', 'http://user:secret@localhost:5173', 'http://localhost:5173/?token=secret']) assert.throws(() => localFrontend(target));
});

test('live screenshot projections omit contacts, credentials, non-demo projects and free-form personal text', () => {
  const identity = sanitizeLive('/auth/me', { id: 1, email: 'demo.employee001@example.com', full_name: 'PRIVATE', role: 'manager', is_active: true, salary: 100 }, 1);
  assert.equal(identity.full_name, 'Demo Manager');
  assert.equal(identity.salary, undefined);
  assert.throws(() => sanitizeLive('/auth/me', { id: 2, email: 'other@example.com' }, 1));
  const raw = { id: 7, name: '[DEMO:v1] PRIVATE', description: 'PRIVATE', client_name: 'PRIVATE', staffing: [{ role: 'PRIVATE', seniority: 'Senior', headcount: 1 }], critical_periods: [{ name: 'PRIVATE' }] };
  assert.equal(JSON.stringify(projectForScreenshot(raw)).includes('PRIVATE'), false);
  assert.equal(sanitizeLive('/manager/projects', [{ ...raw, name: 'Legacy project' }], 1).length, 0);
  assert.throws(() => sanitizeLive('/employees', [], 1));
});
