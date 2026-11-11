import assert from 'node:assert/strict';
import { afterEach, beforeEach, test } from 'node:test';
import { getFinalAnalysis, getSession, listKnowledge, startInterview, submitAnswer, SOURCE_CATEGORIES } from '../src/features/interview/api.js';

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

test('saved conversation response must match the requested session and remain ordered', async () => {
  const message = { id: 'message-test', session_id: 'session-test', sequence_number: 0, role: 'assistant', content: 'How is it done?' };
  response = { session_id: 'session-test', selected_knowledge: source, status: 'in_progress', messages: [message] };
  assert.equal((await getSession('session-test')).messages.length, 1);
  response.messages = [{ ...message, sequence_number: 1 }, message];
  await assert.rejects(getSession('session-test'), /invalid response/);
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