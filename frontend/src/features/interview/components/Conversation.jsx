import { useEffect, useRef, useState } from 'react';
import { CheckCircle2, LoaderCircle, RefreshCw, Send } from 'lucide-react';

export default function Conversation({ session, busy, error, completionMessage, onAnswer, onReload, recoveryRequired }) {
  const [answer, setAnswer] = useState('');
  const latestRef = useRef(null);
  const last = session.messages.at(-1);
  const pendingAnswer = last?.role === 'user' ? last.content : null;
  const readOnly = session.status !== 'in_progress';

  useEffect(() => {
    latestRef.current?.scrollIntoView({ block: 'nearest', behavior: 'instant' });
  }, [session.messages, busy, completionMessage]);

  async function submit(event) {
    event.preventDefault();
    if (busy || readOnly || recoveryRequired) return;
    const saved = await onAnswer(pendingAnswer ?? answer);
    if (saved) setAnswer('');
  }

  return <section className="iv2-conversation" aria-label="Interview conversation">
    <div className="iv2-thread" role="log" aria-label="Saved conversation" aria-live="polite" aria-relevant="additions">
      {session.messages.map((message) => <article key={message.id} id={`iv2-message-${message.sequence_number}`}
        className={`iv2-message iv2-message-${message.role}`}>
        <span className="iv2-speaker">{message.role === 'assistant' ? 'Helix interviewer' : 'You'}</span><p>{message.content}</p>
      </article>)}
      {!session.messages.length && <p className="iv2-state">No saved interview messages.</p>}
      {busy && <p className="iv2-typing" role="status"><LoaderCircle size={17} className="iv2-spin" />Helix is considering your response...</p>}
      <div ref={latestRef} />
    </div>
    {error && <div className="iv2-alert" role="alert"><p>{error}</p>{recoveryRequired &&
      <button type="button" className="iv2-button" onClick={onReload} disabled={busy}><RefreshCw size={16} />Reload saved conversation</button>}</div>}
    {readOnly ? <div className="iv2-completion" role="status"><CheckCircle2 size={20} /><p>{session.status === 'completed'
      ? completionMessage || 'Interview completed.' : 'This interview is no longer active.'}</p></div>
      : <form className="iv2-composer" onSubmit={submit}>
        {pendingAnswer !== null ? <div className="iv2-pending-answer"><p>Your answer is saved. The interviewer response is pending.</p>
          <button className="iv2-button iv2-primary" disabled={busy || recoveryRequired} type="submit"><RefreshCw size={16} />Retry follow-up</button></div>
          : <><label htmlFor="iv2-answer">Your answer</label><textarea id="iv2-answer" value={answer} maxLength={200000}
            onChange={(event) => setAnswer(event.target.value)} disabled={busy || recoveryRequired || !last}
            placeholder="Write your response..." rows={3} />
            <div className="iv2-composer-footer"><span>{answer.length.toLocaleString()} / 200,000</span>
              <button type="submit" className="iv2-button iv2-primary" disabled={busy || recoveryRequired || !answer.trim() || !last}>
                {busy ? <LoaderCircle size={16} className="iv2-spin" /> : <Send size={16} />}{busy ? 'Waiting...' : 'Send answer'}</button></div></>}
      </form>}
  </section>;
}