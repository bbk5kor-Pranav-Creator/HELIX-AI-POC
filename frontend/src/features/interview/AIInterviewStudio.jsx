import { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ArrowLeft, Grid2X2, LoaderCircle, MessageSquare, Plus, RefreshCw, Sparkles } from 'lucide-react';
import EmployeeProfileMenu from '../../components/common/EmployeeProfileMenu';
import { getFinalAnalysis, getSession, startInterview, submitAnswer } from './api';
import KnowledgeItemPicker from './components/KnowledgeItemPicker';
import Conversation from './components/Conversation';
import FinalAnalysis from './components/FinalAnalysis';
import '../../pages/employee.css';
import './styles/ai-interview-studio.css';

export default function AIInterviewStudio() {
  const [params, setParams] = useSearchParams();
  const sessionId = params.get('session_id');
  const [session, setSession] = useState(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(Boolean(sessionId));
  const [error, setError] = useState('');
  const [recoveryRequired, setRecoveryRequired] = useState(false);
  const [completionMessage, setCompletionMessage] = useState('');
  const [revision, setRevision] = useState(0);
  const [analysis, setAnalysis] = useState({ record: null, loading: false, error: '' });
  const [analysisRetry, setAnalysisRetry] = useState(0);
  const requestInFlight = useRef(false);
  const active = session?.session_id === sessionId ? session : null;
  const completedId = active?.status === 'completed' ? active.session_id : null;

  useEffect(() => {
    if (!sessionId) return undefined;
    const controller = new AbortController();
    getSession(sessionId, controller.signal).then((saved) => {
      if (controller.signal.aborted) return;
      setSession(saved);
      setRecoveryRequired(false);
      setError('');
    }).catch((failure) => {
      if (!controller.signal.aborted) setError(failure.message);
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [sessionId, revision]);

  useEffect(() => {
    if (!completedId) return undefined;
    const controller = new AbortController();
    getFinalAnalysis(completedId, controller.signal).then((record) => {
      if (!controller.signal.aborted) setAnalysis({ record, loading: false, error: '' });
    }).catch((failure) => {
      if (!controller.signal.aborted) setAnalysis({ record: null, loading: false, error: failure.message });
    });
    return () => controller.abort();
  }, [completedId, analysisRetry]);

  async function begin(item, category) {
    if (requestInFlight.current) return;
    requestInFlight.current = true;
    setBusy(true);
    setError('');
    try {
      const created = await startInterview(item.id, category);
      setSession({ ...created, messages: [{ id: 'opening', role: 'assistant', content: created.opening_question, sequence_number: 0 }] });
      setLoading(true);
      setParams({ session_id: created.session_id });
    } catch (failure) {
      setError(failure.message || 'The interview could not be started.');
    } finally {
      requestInFlight.current = false;
      setBusy(false);
    }
  }

  async function answer(text) {
    if (requestInFlight.current || !active) return false;
    requestInFlight.current = true;
    setBusy(true);
    setError('');
    setRecoveryRequired(false);
    let response;
    try {
      response = await submitAnswer(active.session_id, text);
      setCompletionMessage(response.interviewer_response.completion_message || '');
      const saved = await getSession(active.session_id);
      setSession(saved);
      if (saved.status === 'completed') setAnalysis({ record: null, loading: true, error: '' });
      return true;
    } catch (failure) {
      setError(failure.message || 'The response could not be retrieved.');
      try {
        const saved = await getSession(active.session_id);
        setSession(saved);
        if (saved.status === 'completed') setAnalysis({ record: null, loading: true, error: '' });
        return saved.messages.length > active.messages.length;
      } catch {
        setRecoveryRequired(true);
        return Boolean(response);
      }
    } finally {
      requestInFlight.current = false;
      setBusy(false);
    }
  }

  function reload() {
    setLoading(true);
    setError('');
    setRevision((value) => value + 1);
  }

  function newInterview() {
    if (requestInFlight.current) return;
    setSession(null);
    setError('');
    setLoading(false);
    setCompletionMessage('');
    setRecoveryRequired(false);
    setAnalysis({ record: null, loading: false, error: '' });
    setParams({});
  }

  return <div className="employee-app iv2-app">
    <header className="login-header employee-topbar"><div className="header-brand topbar-brand">
      <img src="/bosch-logo.png" alt="Bosch" className="bosch-logo-image" /><div className="header-divider topbar-divider" />
      <div className="platform-brand"><h1>Helix Agentic Platform</h1><p>From operational realities to aligned SOPs, with AI</p></div>
    </div><EmployeeProfileMenu placement="header" profileClassName="employee-profile" /></header>
    <div className="employee-body"><aside className="employee-sidebar"><nav aria-label="Employee workspace">
      <Link to="/employee" className="sidebar-item active"><Sparkles size={17} />Studio</Link>
      <Link to="/employee/dashboard" className="sidebar-item"><Grid2X2 size={17} />Dashboard</Link>
    </nav><EmployeeProfileMenu placement="sidebar" wrapperClassName="sidebar-bottom" profileClassName="sidebar-user" /></aside>
      <main className="employee-main iv2-main">
        <Link to="/employee" className="iv2-back"><ArrowLeft size={16} />Back to Studio</Link>
        <div className="iv2-page-heading"><div><span className="iv2-label">Employee workspace</span><h1><MessageSquare size={25} />AI Interview Studio</h1></div>
          {sessionId && <button className="iv2-button" type="button" disabled={busy || loading} onClick={newInterview}><Plus size={16} />New interview</button>}</div>
        {active && <div className="iv2-source-bar"><div><span className="iv2-label">Selected source · {active.selected_knowledge.source_type}</span><strong>{active.selected_knowledge.title}</strong></div>
          <span className={`iv2-status iv2-status-${active.status}`}>{active.status === 'in_progress' ? 'In progress' : active.status === 'completed' ? 'Completed' : 'Failed'}</span></div>}
        {!sessionId ? <KnowledgeItemPicker onStart={begin} busy={busy} error={error} />
          : loading ? <p className="iv2-state" role="status"><LoaderCircle size={20} className="iv2-spin" />Loading saved conversation...</p>
            : !active ? <div className="iv2-alert" role="alert"><p>{error || 'Interview session is unavailable.'}</p><button className="iv2-button" type="button" onClick={reload}><RefreshCw size={16} />Retry session</button></div>
              : <><Conversation key={active.session_id} session={active} busy={busy} error={error} completionMessage={completionMessage}
                onAnswer={answer} onReload={reload} recoveryRequired={recoveryRequired} />
                {completedId && <FinalAnalysis record={analysis.record} loading={analysis.loading || !analysis.record && !analysis.error}
                  error={analysis.error} onRetry={() => { setAnalysis({ record: null, loading: true, error: '' }); setAnalysisRetry((value) => value + 1); }} />}</>}
      </main>
    </div>
  </div>;
}