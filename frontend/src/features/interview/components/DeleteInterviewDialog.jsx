import { AlertTriangle, LoaderCircle, Trash2 } from 'lucide-react';
import WorkspaceDialog from './WorkspaceDialog';

export default function DeleteInterviewDialog({ session, deleting, onConfirm, onClose }) {
  return <WorkspaceDialog open={Boolean(session)} title="Delete interview permanently?"
    className="iv2-delete-dialog" onClose={onClose}>
    {session && <>
      <div className="iv2-delete-warning">
        <span className="iv2-delete-warning-icon"><AlertTriangle size={18} /></span>
        <div><strong>{session.source_title}</strong>
          <p>This permanently deletes the interview, its messages, and its saved analysis. The original knowledge source will remain.</p></div>
      </div>
      <div className="iv2-dialog-actions">
        <button type="button" className="iv2-button" onClick={onClose} disabled={deleting}>Cancel</button>
        <button type="button" className="iv2-button iv2-danger-button" onClick={onConfirm} disabled={deleting}>
          {deleting ? <LoaderCircle size={16} className="iv2-spin" /> : <Trash2 size={16} />}
          {deleting ? 'Deleting...' : 'Delete permanently'}
        </button>
      </div>
    </>}
  </WorkspaceDialog>;
}