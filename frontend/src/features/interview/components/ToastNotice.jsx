import { AlertCircle, CheckCircle2, X } from 'lucide-react';

export default function ToastNotice({ toast, onDismiss }) {
  if (!toast) return null;
  const Icon = toast.tone === 'error' ? AlertCircle : CheckCircle2;
  return <div className={`iv2-toast iv2-toast-${toast.tone}`} role={toast.tone === 'error' ? 'alert' : 'status'}>
    <Icon size={18} aria-hidden="true" />
    <span>{toast.message}</span>
    <button type="button" className="iv2-icon-button" aria-label="Dismiss notification" onClick={onDismiss}>
      <X size={16} />
    </button>
  </div>;
}