import { getEmployeeSession } from '../../utils/auth.js';

const BASE_PATH = '/api/interview/v2';
export const SOURCE_CATEGORIES = ['Plain Text', 'Public URL', 'Audio', 'Video', 'Docs'];
const STATUSES = ['in_progress', 'completed', 'failed'];
const ANALYSIS_SECTIONS = [
  'process_understanding', 'roles_and_responsibilities', 'process_execution',
  'exceptions_and_challenges', 'knowledge_gaps', 'document_vs_practice', 'recommendations',
];

async function request(path, { method = 'GET', body, signal } = {}) {
  const token = getEmployeeSession()?.accessToken;
  if (!token) throw new Error('Your Employee session is missing. Please sign in again.');
  const response = await fetch(`${BASE_PATH}${path}`, {
    method, signal, cache: 'no-store',
    headers: {
      Authorization: `Bearer ${token}`,
      ...(body ? { 'Content-Type': 'application/json' } : {}),
    },
    ...(body ? { body: JSON.stringify(body) } : {}),
  });
  if (response.status === 204) return null;
  let data;
  try {
    data = await response.json();
  } catch {
    throw new Error('The interview service returned an unreadable response.');
  }
  if (!response.ok) {
    const error = new Error(response.status === 401
      ? 'Your Employee session has expired. Please sign in again.'
      : typeof data?.detail === 'string' ? data.detail : 'The interview request failed. Please retry.');
    error.status = response.status;
    throw error;
  }
  return data;
}

function requireResponse(condition) {
  if (!condition) throw new Error('The interview service returned an invalid response.');
}

function validSource(source) {
  return typeof source?.id === 'string' && typeof source.title === 'string'
    && typeof source.source_type === 'string';
}

function validMessage(message, sessionId) {
  return typeof message?.id === 'string' && message.session_id === sessionId
    && Number.isInteger(message.sequence_number) && message.sequence_number >= 0
    && ['assistant', 'user'].includes(message.role) && typeof message.content === 'string';
}

function validSessionSummary(session) {
  return typeof session?.session_id === 'string' && session.session_id.length > 0
    && typeof session.source_title === 'string' && session.source_title.length > 0
    && typeof session.source_type === 'string' && session.source_type.length > 0
    && STATUSES.includes(session.status)
    && typeof session.created_at === 'string' && typeof session.updated_at === 'string'
    && Number.isInteger(session.message_count) && session.message_count >= 0
    && !Object.hasOwn(session, 'source_content_snapshot');
}

export async function listKnowledge(category, signal) {
  requireResponse(SOURCE_CATEGORIES.includes(category));
  const data = await request(`/knowledge?category=${encodeURIComponent(category)}`, { signal });
  requireResponse(data?.category === category && Array.isArray(data.items)
    && data.items.every(validSource));
  return data.items;
}

export async function listSessions(signal) {
  const data = await request('/sessions', { signal });
  requireResponse(Array.isArray(data?.sessions)
    && data.sessions.every(validSessionSummary));
  return data.sessions;
}

export async function deleteSession(sessionId) {
  requireResponse(typeof sessionId === 'string' && sessionId.length > 0);
  await request(`/sessions/${encodeURIComponent(sessionId)}`, { method: 'DELETE' });
}

export async function startInterview(sourceId, category) {
  const data = await request('/sessions', {
    method: 'POST', body: { knowledge_source_id: sourceId, source_category: category },
  });
  requireResponse(typeof data?.session_id === 'string' && validSource(data.selected_knowledge)
    && data.selected_knowledge.id === sourceId && data.status === 'in_progress'
    && typeof data.opening_question === 'string' && data.opening_question.trim());
  return data;
}

export async function getSession(sessionId, signal) {
  const data = await request(`/sessions/${encodeURIComponent(sessionId)}`, { signal });
  requireResponse(data?.session_id === sessionId && validSource(data.selected_knowledge)
    && STATUSES.includes(data.status) && Array.isArray(data.messages)
    && data.messages.every((message) => validMessage(message, sessionId))
    && data.messages.every((message, index) => !index
      || data.messages[index - 1].sequence_number < message.sequence_number));
  return data;
}

export async function submitAnswer(sessionId, answerText) {
  const data = await request(`/sessions/${encodeURIComponent(sessionId)}/messages`, {
    method: 'POST', body: { answer_text: answerText },
  });
  const turn = data?.interviewer_response;
  requireResponse(data?.session_id === sessionId && STATUSES.includes(data.status)
    && validMessage(data.answer, sessionId)
    && (turn?.status === 'continue' && typeof turn.question === 'string'
      || turn?.status === 'complete' && typeof turn.completion_message === 'string'));
  return data;
}

export async function getFinalAnalysis(sessionId, signal) {
  const data = await request(`/sessions/${encodeURIComponent(sessionId)}/analysis`, {
    method: 'POST', signal,
  });
  const result = data?.analysis;
  const finding = (item) => typeof item?.statement === 'string'
    && typeof item.classification === 'string' && Array.isArray(item.evidence_ids);
  requireResponse(data?.session_id === sessionId && typeof data.id === 'string'
    && finding(result?.executive_summary)
    && ANALYSIS_SECTIONS.every((section) => Array.isArray(result?.[section])
      && result[section].every(finding))
    && Array.isArray(result?.evidence)
    && result.evidence.every((item) => typeof item?.id === 'string' && typeof item.quote === 'string'));
  return data;
}