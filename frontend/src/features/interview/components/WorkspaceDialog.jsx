import { useEffect, useId, useRef } from 'react';
import { X } from 'lucide-react';

export default function WorkspaceDialog({ open, title, onClose, children, className = '' }) {
  const dialogRef = useRef(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  function closeFromBackdrop(event) {
    if (event.target === event.currentTarget) onClose();
  }

  return <dialog ref={dialogRef} className={`iv2-dialog ${className}`}
    aria-labelledby={titleId} onCancel={(event) => { event.preventDefault(); onClose(); }}
    onKeyDown={(event) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        onClose();
      }
    }}
    onClick={closeFromBackdrop}>
    <section className="iv2-dialog-panel">
      <header className="iv2-dialog-header">
        <h2 id={titleId}>{title}</h2>
        <button type="button" className="iv2-icon-button" aria-label={`Close ${title}`} onClick={onClose}>
          <X size={18} />
        </button>
      </header>
      {children}
    </section>
  </dialog>;
}