import { ArrowUpRight, MessageSquare } from 'lucide-react';
import { formatInterviewDate } from '../utils/formatInterviewDate';

const STUDIO_PATH = '/employee/studio/ai-interview';
const statusLabels = { completed: 'Completed', in_progress: 'In progress', failed: 'Failed' };

export default function InterviewAnalytics({ state, navigate, onRetry }) {
  const { sessions, loading, error } = state;
  const counts = {
    completed: sessions.filter((session) => session.status === 'completed').length,
    in_progress: sessions.filter((session) => session.status === 'in_progress').length,
    failed: sessions.filter((session) => session.status === 'failed').length,
  };
  const recent = [...sessions].sort((first, second) => new Date(second.updated_at) - new Date(first.updated_at)).slice(0, 5);

  return <section className="dashboard-panel interview-participation" aria-label="AI interview participation">
    <div className="panel-header">
      <div><h3>AI INTERVIEW PARTICIPATION</h3></div>
      <div className="interview-panel-actions">
        {!loading && !error && <span className="participation-status">{sessions.length} total</span>}
        <button type="button" className="interview-link" onClick={() => navigate(`${STUDIO_PATH}?history=1`)}>View All <ArrowUpRight size={14} /></button>
      </div>
    </div>
    {loading ? <div className="interview-analytics-state" role="status">Loading interviews...</div>
      : error ? <div className="interview-analytics-state" role="alert">
        <span>Unable to load interviews: {error}</span>
        <button type="button" className="interview-link" onClick={onRetry}>Retry</button>
      </div>
        : <>
          <div className="interview-status-summary" aria-label="Interview status counts">
            <div><strong>{counts.completed}</strong><span>Completed</span></div>
            <div><strong>{counts.in_progress}</strong><span>In progress</span></div>
            <div><strong>{counts.failed}</strong><span>Failed</span></div>
          </div>
          {!sessions.length ? <div className="participation-empty">
            <div className="participation-icon"><MessageSquare size={19} /></div>
            <div><strong>No interview sessions yet</strong>
              <p>Start an AI Interview Studio session to capture operational realities and daily workarounds.</p></div>
            <button type="button" onClick={() => navigate(STUDIO_PATH)}>Open Interview Studio <ArrowUpRight size={14} /></button>
          </div> : <>
            <div className="interview-activity-heading"><h4>Recent Interview Activity</h4></div>
          <ul className="interview-activity-list">
            {recent.map((session) => <li className="interview-activity-row" key={session.session_id}>
              <div className="interview-activity-source"><strong>{session.source_title}</strong><span>{session.source_type}</span></div>
              <span className={`interview-activity-status status-${session.status}`}>{statusLabels[session.status]}</span>
              <span className="interview-activity-date">{formatInterviewDate(session.updated_at)}</span>
              <span className="interview-activity-messages">{session.message_count} {session.message_count === 1 ? 'message' : 'messages'}</span>
              <button type="button" className="interview-link" aria-label={`Open interview: ${session.source_title}`}
                onClick={() => navigate(`${STUDIO_PATH}?${new URLSearchParams({ session_id: session.session_id })}`)}>Open <ArrowUpRight size={14} /></button>
            </li>)}
          </ul>
          </>}
        </>}
  </section>;
}