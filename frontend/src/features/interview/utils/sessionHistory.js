export function removeHistorySession(sessions, deletedSessionId) {
  return sessions.filter((session) => session.session_id !== deletedSessionId);
}

export function shouldClearActiveSession(activeSessionId, deletedSessionId) {
  return Boolean(activeSessionId && activeSessionId === deletedSessionId);
}