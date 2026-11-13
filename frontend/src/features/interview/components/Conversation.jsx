import { useEffect, useRef, useState } from 'react';
import { CheckCircle2, CircleUserRound, LoaderCircle, RefreshCw, Send, Sparkles } from 'lucide-react';
import { formatInterviewDate } from '../utils/formatInterviewDate';

export default function Conversation({ session, busy, error, completionMessage, onAnswer, onReload, recoveryRequired }) {
  const [answer, setAnswer] = useState('');
  const threadRef = useRef(null);
  const shouldFollowLatest = useRef(true);
  const last = session.messages.at(-1);
  const pendingAnswer = last?.role === 'user' ? last.content : null;
  const readOnly = session.status !== 'in_progress';

  useEffect(() => {
    const thread = threadRef.current;
    if (!thread || !shouldFollowLatest.current) return;
    thread.scrollTo({ top: thread.scrollHeight, behavior: 'smooth' });
  }, [session.messages, busy, completionMessage]);

  function trackScrollPosition() {
    const thread = threadRef.current;
    if (!thread) return;
    shouldFollowLatest.current = thread.scrollHeight - thread.scrollTop - thread.clientHeight < 72;
  }

  async function submit(event) {
    event.preventDefault();
    if (busy || readOnly || recoveryRequired) return;
    const saved = await onAnswer(pendingAnswer ?? answer);
    if (saved) setAnswer('');
  }

  return <section className="iv2-conversation" aria-label="Interview conversation" aria-busy={busy}>
    <div ref={threadRef} className="iv2-thread" role="log" aria-label="Saved conversation"
      aria-live="polite" aria-relevant="additions" onScroll={trackScrollPosition}>
      {session.messages.map((message) => <article key={message.id} id={`iv2-message-${message.sequence_number}`}
        className={`iv2-message-row iv2-message-row-${message.role}`}>
        <span className={`iv2-message-avatar iv2-avatar-${message.role}`} aria-hidden="true">
          {message.role === 'assistant' ? <Sparkles size={16} /> : <CircleUserRound size={17} />}
        </span>
        <div className={`iv2-message iv2-message-${message.role}`}>
          <div className="iv2-message-heading"><strong>{message.role === 'assistant' ? 'Helix' : 'You'}</strong>
            <span>{message.role === 'assistant' ? 'Interviewer' : 'Candidate'}</span>
            {message.created_at && <time dateTime={message.created_at}>{formatInterviewDate(message.created_at, { hour: 'numeric', minute: '2-digit' })}</time>}
          </div>
          <p>{message.content}</p>
        </div>
      </article>)}
      {!session.messages.length && <p className="iv2-thread-empty">No saved messages in this interview.</p>}
      {busy && <div className="iv2-typing" role="status"><span className="iv2-typing-avatar"><Sparkles size={15} /></span>
        <span className="iv2-typing-copy"><strong>Helix is composing a response</strong><span className="iv2-typing-dots" aria-hidden="true"><i /><i /><i /></span></span>
      </div>}
    </div>
    {error && <div className="iv2-inline-error" role="alert"><p>{error}</p>{recoveryRequired &&
      <button type="button" className="iv2-button" onClick={onReload} disabled={busy}><RefreshCw size={16} />Reload conversation</button>}</div>}
    {readOnly ? <div className={`iv2-completion iv2-completion-${session.status}`} role="status">
      <CheckCircle2 size={19} /><div><strong>{session.status === 'completed' ? 'Interview complete' : 'Interview ended'}</strong>
        <p>{session.status === 'completed' ? completionMessage || 'Your interview is saved.' : 'This interview is preserved as history and cannot be continued.'}</p></div></div>
      : <form className="iv2-composer" onSubmit={submit}>
        {pendingAnswer !== null ? <div className="iv2-pending-answer"><p>Your response is saved. The interviewer turn is pending.</p>
          <button className="iv2-button iv2-primary" disabled={busy || recoveryRequired} type="submit"><RefreshCw size={16} />Retry response</button></div>
          : <><label htmlFor="iv2-answer">Your response</label>
            <div className="iv2-composer-field"><textarea id="iv2-answer" value={answer} maxLength={200000}
              onChange={(event) => setAnswer(event.target.value)} disabled={busy || recoveryRequired || !last}
              placeholder="Type your response..." rows={3} />
              <button type="submit" className="iv2-send-button" aria-label="Send response"
                disabled={busy || recoveryRequired || !answer.trim() || !last}>
                {busy ? <LoaderCircle size={18} className="iv2-spin" /> : <Send size={18} />}
              </button></div>
            <div className="iv2-composer-footer"><span>{answer.length.toLocaleString()} / 200,000</span>
              <span>{busy ? 'Waiting for Helix...' : 'Enter a considered response'}</span></div></>}
      </form>}
  </section>;
}