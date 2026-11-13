import assert from 'node:assert/strict';
import { afterEach, beforeEach, test } from 'node:test';
import { deleteSession, getFinalAnalysis, getSession, listKnowledge, listSessions, startInterview, submitAnswer, SOURCE_CATEGORIES } from '../src/features/interview/api.js';
import { removeHistorySession, shouldClearActiveSession } from '../src/features/interview/utils/sessionHistory.js';

const originalFetch = globalThis.fetch;
const originalStorage = globalThis.sessionStorage;
const source = { id: 'source-test', title: 'Procedure', source_type: 'Document' };
let requests;
let response;

beforeEach(() => {
  requests = [];
  response = {};
  globalThis.sessionStorage = {
    getItem: () => JSON.stringify({ role: 'Employee', email: 'test@example.test', accessToken: 'test-only-token' }),
  };
  globalThis.fetch = async (url, options) => {
    requests.push({ url, options });
    return { ok: true, json: async () => response };
  };
});

afterEach(() => {
  globalThis.fetch = originalFetch;
  globalThis.sessionStorage = originalStorage;
});

test('all five categories are encoded independently and use the existing employee token', async () => {
  for (const category of SOURCE_CATEGORIES) {
    response = { category, items: [{ ...source, metadata: {}, created_at: '2026-11-05' }] };
    assert.equal((await listKnowledge(category))[0].id, source.id);
    assert.equal(requests.at(-1).url, `/api/interview/v2/knowledge?category=${encodeURIComponent(category)}`);
    assert.equal(requests.at(-1).options.headers.Authorization, 'Bearer test-only-token');
  }
  assert.equal(SOURCE_CATEGORIES.length, 5);
});

test('start submits exactly one selected source and returns the provider opening question', async () => {
  response = { session_id: 'session-test', selected_knowledge: source, status: 'in_progress', opening_question: 'How is the procedure performed?' };
  const result = await startInterview(source.id, 'Docs');
  assert.equal(result.opening_question, response.opening_question);
  assert.deepEqual(JSON.parse(requests[0].options.body), { knowledge_source_id: source.id, source_category: 'Docs' });
});

test('new starts create independent sessions rather than reusing a previous ID', async () => {
  const sessionIds = ['session-first', 'session-second'];
  globalThis.fetch = async (url, options) => {
    requests.push({ url, options });
    return {
      ok: true,
      json: async () => ({
        session_id: sessionIds[requests.length - 1], selected_knowledge: source,
        status: 'in_progress', opening_question: 'What would you like to discuss?',
      }),
    };
  };
  const first = await startInterview(source.id, 'Docs');
  const second = await startInterview(source.id, 'Docs');
  assert.notEqual(first.session_id, second.session_id);
  assert.deepEqual(requests.map(({ options }) => options.method), ['POST', 'POST']);
});

test('saved conversation response must match the requested session and remain ordered', async () => {
  const message = { id: 'message-test', session_id: 'session-test', sequence_number: 0, role: 'assistant', content: 'How is it done?' };
  response = { session_id: 'session-test', selected_knowledge: source, status: 'in_progress', messages: [message] };
  assert.equal((await getSession('session-test')).messages.length, 1);
  response.messages = [{ ...message, sequence_number: 1 }, message];
  await assert.rejects(getSession('session-test'), /invalid response/);
});

test('refresh restoration returns the exact saved ordered conversation for the requested ID', async () => {
  const savedSessions = {
    'session-one': [
      { id: 'one-0', session_id: 'session-one', sequence_number: 0, role: 'assistant', content: 'Opening one?' },
      { id: 'one-1', session_id: 'session-one', sequence_number: 1, role: 'user', content: 'Answer one.' },
      { id: 'one-2', session_id: 'session-one', sequence_number: 2, role: 'assistant', content: 'Follow-up one?' },
    ],
    'session-two': [
      { id: 'two-0', session_id: 'session-two', sequence_number: 0, role: 'assistant', content: 'Opening two?' },
    ],
  };
  globalThis.fetch = async (url, options) => {
    requests.push({ url, options });
    const sessionId = url.split('/').at(-1);
    return {
      ok: true,
      json: async () => ({
        session_id: sessionId, selected_knowledge: source,
        status: 'in_progress', messages: savedSessions[sessionId],
      }),
    };
  };

  const first = await getSession('session-one');
  const second = await getSession('session-two');
  assert.deepEqual(first.messages, savedSessions['session-one']);
  assert.deepEqual(second.messages, savedSessions['session-two']);
  assert.equal(requests[0].url, '/api/interview/v2/sessions/session-one');
  assert.equal(requests[1].url, '/api/interview/v2/sessions/session-two');
});

test('history returns validated owner-scoped summaries and supports an empty result', async () => {
  const summary = {
    session_id: 'session-test', source_title: 'Procedure', source_type: 'Document',
    status: 'in_progress', created_at: '2026-11-12T10:00:00Z',
    updated_at: '2026-11-12T10:05:00Z', message_count: 3,
  };
  response = { sessions: [summary] };
  assert.deepEqual(await listSessions(), [summary]);
  assert.equal(requests[0].url, '/api/interview/v2/sessions');
  assert.equal(requests[0].options.headers.Authorization, 'Bearer test-only-token');

  response = { sessions: [] };
  assert.deepEqual(await listSessions(), []);
  response = { sessions: [{ ...summary, source_content_snapshot: 'must not be returned' }] };
  await assert.rejects(listSessions(), /invalid response/);
});

test('history selection retrieves the selected session and its completed analysis by ID', async () => {
  const summary = {
    session_id: 'completed-session', source_title: 'Procedure', source_type: 'Document',
    status: 'completed', created_at: '2026-11-12T10:00:00Z',
    updated_at: '2026-11-12T10:05:00Z', message_count: 4,
  };
  response = { sessions: [summary] };
  const [selected] = await listSessions();
  response = {
    session_id: selected.session_id, selected_knowledge: source, status: 'completed',
    messages: [],
  };
  await getSession(selected.session_id);
  assert.equal(requests[1].url, `/api/interview/v2/sessions/${selected.session_id}`);

  const finding = { statement: 'Insufficient evidence.', classification: 'unknown_or_unverified', evidence_ids: [] };
  const analysis = { executive_summary: finding, evidence: [] };
  for (const section of ['process_understanding', 'roles_and_responsibilities', 'process_execution', 'exceptions_and_challenges', 'knowledge_gaps', 'document_vs_practice', 'recommendations']) analysis[section] = [finding];
  response = { id: 'analysis-test', session_id: selected.session_id, analysis };
  await getFinalAnalysis(selected.session_id);
  assert.equal(requests[2].url, `/api/interview/v2/sessions/${selected.session_id}/analysis`);
  assert.equal(requests[2].options.method, 'POST');
});

test('delete sends an authenticated owner-scoped request and rejects failures', async () => {
  globalThis.fetch = async (url, options) => {
    requests.push({ url, options });
    return { ok: true, status: 204 };
  };
  await deleteSession('selected session');
  assert.equal(requests[0].url, '/api/interview/v2/sessions/selected%20session');
  assert.equal(requests[0].options.method, 'DELETE');
  assert.equal(requests[0].options.headers.Authorization, 'Bearer test-only-token');

  globalThis.fetch = async () => ({
    ok: false, status: 500, json: async () => ({ detail: 'Deletion failed.' }),
  });
  await assert.rejects(deleteSession('session-test'), (error) => (
    error.status === 500 && error.message === 'Deletion failed.'
  ));
});

test('successful deletion removes only that history item and clears only its active session', () => {
  const sessions = [
    { session_id: 'active-session' },
    { session_id: 'other-session' },
  ];
  assert.deepEqual(removeHistorySession(sessions, 'active-session'), [sessions[1]]);
  assert.equal(shouldClearActiveSession('active-session', 'active-session'), true);
  assert.equal(shouldClearActiveSession('other-session', 'active-session'), false);
  assert.equal(shouldClearActiveSession(null, 'active-session'), false);
  assert.equal(sessions.length, 2);
});

test('answer endpoint accepts the backend adaptive turn contract', async () => {
  response = {
    session_id: 'session-test', status: 'in_progress',
    answer: { id: 'answer-test', session_id: 'session-test', sequence_number: 1, role: 'user', content: 'My answer.' },
    interviewer_response: { status: 'continue', question: 'What follows?', completion_message: null, ready_for_analysis: false },
  };
  assert.equal((await submitAnswer('session-test', 'My answer.')).interviewer_response.question, 'What follows?');
  assert.deepEqual(JSON.parse(requests[0].options.body), { answer_text: 'My answer.' });
});

test('analysis endpoint parses every required structured finding section', async () => {
  const finding = { statement: 'Insufficient evidence.', classification: 'unknown_or_unverified', evidence_ids: [] };
  const analysis = { executive_summary: finding, evidence: [] };
  for (const section of ['process_understanding', 'roles_and_responsibilities', 'process_execution', 'exceptions_and_challenges', 'knowledge_gaps', 'document_vs_practice', 'recommendations']) analysis[section] = [finding];
  response = { id: 'analysis-test', session_id: 'session-test', analysis };
  assert.equal((await getFinalAnalysis('session-test')).analysis, analysis);
  assert.equal(requests[0].options.method, 'POST');
  delete analysis.knowledge_gaps;
  await assert.rejects(getFinalAnalysis('session-test'), /invalid response/);
});

test('missing employee auth does not send an API request', async () => {
  globalThis.sessionStorage.getItem = () => null;
  await assert.rejects(listKnowledge('Docs'), /sign in again/);
  assert.equal(requests.length, 0);
});

test('API failure retains safe server detail and status for retry handling', async () => {
  globalThis.fetch = async () => ({ ok: false, status: 502, json: async () => ({ detail: 'The provider could not complete the request.' }) });
  await assert.rejects(submitAnswer('session-test', 'My answer.'), (error) => error.status === 502 && /could not complete/.test(error.message));
});

test('expired auth and unreadable responses have clear client errors', async () => {
  globalThis.fetch = async () => ({ ok: false, status: 401, json: async () => ({}) });
  await assert.rejects(listKnowledge('Docs'), /expired/);
  globalThis.fetch = async () => ({ json: async () => { throw new Error('invalid JSON'); } });
  await assert.rejects(listKnowledge('Docs'), /unreadable response/);
});