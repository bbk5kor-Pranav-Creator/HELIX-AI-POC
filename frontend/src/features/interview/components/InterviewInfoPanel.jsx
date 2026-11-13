import { Clock3, FileText, MessageSquareText, Sparkles } from 'lucide-react';
import { formatInterviewDate } from '../utils/formatInterviewDate';

function Detail({ label, value }) {
  return <div className="iv2-info-detail"><span>{label}</span><strong>{value}</strong></div>;
}

export default function InterviewInfoPanel({ session, onSourceDetails, onInterviewDetails }) {
  const messages = session?.messages || [];
  const questionCount = messages.filter((message) => message.role === 'assistant').length;

  return <aside className="iv2-info-panel" aria-label="Interview information">
    <div className="iv2-info-heading"><span className="iv2-info-icon"><FileText size={17} /></span>
      <div><span className="iv2-eyebrow">SESSION BRIEF</span><h2>Interview details</h2></div></div>
    {session ? <>
      <div className="iv2-info-source">
        <span className="iv2-info-source-kind"><FileText size={14} />{session.selected_knowledge.source_type}</span>
        <strong>{session.selected_knowledge.title}</strong>
        <button type="button" className="iv2-text-action" onClick={onSourceDetails}>Source details <span aria-hidden="true">↗</span></button>
      </div>
      <div className="iv2-info-group">
        <Detail label="Status" value={session.status === 'in_progress' ? 'In progress'
          : session.status === 'completed' ? 'Completed' : 'Failed'} />
        <Detail label="Started" value={formatInterviewDate(session.created_at)} />
        <Detail label="Last activity" value={formatInterviewDate(session.updated_at)} />
      </div>
      <div className="iv2-count-grid">
        <div><MessageSquareText size={16} /><strong>{messages.length}</strong><span>Messages</span></div>
        <div><Sparkles size={16} /><strong>{questionCount}</strong><span>Questions</span></div>
      </div>
      <button type="button" className="iv2-details-button" onClick={onInterviewDetails}>
        <Clock3 size={15} />View session details
      </button>
      <p className="iv2-info-footnote">Question count reflects saved interviewer turns. No estimated progress is shown.</p>
    </> : <div className="iv2-info-empty">
      <span className="iv2-info-empty-icon"><FileText size={18} /></span>
      <strong>No interview selected</strong>
      <span>Session details appear here when you open an interview.</span>
    </div>}
  </aside>;
}