import { Link } from 'react-router-dom';
import { ArrowRight, History, Plus, Search, Sparkles, Trash2, X } from 'lucide-react';
import EmployeeProfileMenu from '../../../components/common/EmployeeProfileMenu';
import { formatInterviewDate } from '../utils/formatInterviewDate';

function InterviewList({ sessions, selectedId, busy, loading, deletingSessionId, query, onSelect, onDelete }) {
  const normalizedQuery = query.trim().toLocaleLowerCase();
  const visibleSessions = sessions.filter((session) => (
    !normalizedQuery
    || `${session.source_title} ${session.source_type} ${session.status}`
      .toLocaleLowerCase().includes(normalizedQuery)
  ));

  if (loading) return <p className="iv2-sidebar-state" role="status">Loading history...</p>;
  if (!sessions.length) return <p className="iv2-sidebar-state">No interviews yet.</p>;
  if (!visibleSessions.length) return <p className="iv2-sidebar-state">No matches found.</p>;

  return <ul className="iv2-history-list">
    {visibleSessions.map((session) => {
      const statusLabel = session.status === 'in_progress' ? 'In progress'
        : session.status === 'completed' ? 'Completed' : 'Failed';
      const actionLabel = session.status === 'in_progress' ? 'Continue'
        : session.status === 'completed' ? 'View report' : 'View history';
      return <li className={`iv2-history-row${selectedId === session.session_id ? ' is-selected' : ''}`} key={session.session_id}>
        <button type="button" className={`iv2-history-item${selectedId === session.session_id ? ' is-selected' : ''}`}
          aria-current={selectedId === session.session_id ? 'page' : undefined}
          aria-label={`${actionLabel}: ${session.source_title}`} disabled={busy || loading || Boolean(deletingSessionId)}
          onClick={() => onSelect(session)}>
          <span className="iv2-history-marker" aria-hidden="true"><History size={15} /></span>
          <span className="iv2-history-copy">
            <strong>{session.source_title}</strong>
            <span className="iv2-history-date">{formatInterviewDate(session.updated_at || session.created_at, { dateStyle: 'medium' })}</span>
            <span className={`iv2-history-status iv2-status-${session.status}`}>
              <span className="iv2-status-dot" aria-hidden="true" />{statusLabel}
            </span>
          </span>
          <span className="iv2-history-count">{session.message_count}</span>
          <ArrowRight className="iv2-history-arrow" size={15} aria-hidden="true" />
        </button>
        <button type="button" className="iv2-history-delete" title={`Delete ${session.source_title}`}
          aria-label={`Delete interview: ${session.source_title}`}
          disabled={busy || loading || Boolean(deletingSessionId)}
          onClick={() => onDelete(session)}>
          {deletingSessionId === session.session_id
            ? <span className="iv2-delete-spinner" aria-hidden="true" />
            : <Trash2 size={15} aria-hidden="true" />}
        </button>
      </li>;
    })}
  </ul>;
}

export function InterviewSidebarContent({
  history, selectedId, busy, deletingSessionId, query, onQueryChange, onRetry, onNewInterview, onSelect, onDelete,
  onClose, compact = false,
}) {
  return <div className={`iv2-sidebar-content${compact ? ' is-compact' : ''}`}>
    <div className="iv2-brand-lockup">
      <span className="iv2-brand-mark"><Sparkles size={18} aria-hidden="true" /></span>
      <span><strong>Helix</strong><small>AI INTERVIEW STUDIO</small></span>
      {compact && <button className="iv2-icon-button iv2-drawer-close" type="button" aria-label="Close interview history" onClick={onClose}><X size={17} /></button>}
    </div>
    <button className="iv2-new-button" type="button" onClick={onNewInterview} disabled={busy}>
      <Plus size={17} />New interview
    </button>
    <nav className="iv2-workspace-nav" aria-label="Employee workspace">
      <Link to="/employee" className="iv2-nav-link"><Sparkles size={16} />Studio</Link>
      <Link to="/employee/dashboard" className="iv2-nav-link"><History size={16} />Dashboard</Link>
    </nav>
    <div className="iv2-history-heading"><span>YOUR HISTORY</span>{history.sessions.length > 0 && <span>{history.sessions.length}</span>}</div>
    <label className="iv2-search-box">
      <Search size={16} aria-hidden="true" />
      <span className="iv2-sr-only">Search interview history</span>
      <input type="search" value={query} onChange={(event) => onQueryChange(event.target.value)}
        placeholder="Search interviews" />
    </label>
    {history.error ? <div className="iv2-sidebar-error" role="alert">
      <p>{history.error}</p>
      <button type="button" onClick={onRetry}>Retry loading history</button>
    </div> : <div className="iv2-history-scroll">
      <InterviewList sessions={history.sessions} selectedId={selectedId} busy={busy}
        loading={history.loading} deletingSessionId={deletingSessionId} query={query}
        onSelect={onSelect} onDelete={onDelete} />
    </div>}
    {!compact && <div className="iv2-sidebar-footer">
      <div className="iv2-interviewer-identity"><span className="iv2-helix-avatar"><Sparkles size={15} /></span>
        <span><strong>Helix</strong><small>AI interviewer</small></span></div>
      <EmployeeProfileMenu placement="sidebar" wrapperClassName="iv2-profile-wrap"
        profileClassName="iv2-profile-trigger" logoutClassName="iv2-profile-logout" />
    </div>}
  </div>;
}

export default function InterviewSidebar(props) {
  return <aside className="iv2-sidebar" aria-label="Interview navigation">
    <InterviewSidebarContent {...props} />
  </aside>;
}