import { useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Info, Menu, PanelLeftClose, PanelLeftOpen, PanelRightClose, PanelRightOpen, Plus, Sparkles } from 'lucide-react';
import EmployeeProfileMenu from '../../components/common/EmployeeProfileMenu';
import { deleteSession, getFinalAnalysis, getSession, listSessions, startInterview, submitAnswer } from './api';
import Conversation from './components/Conversation';
import DeleteInterviewDialog from './components/DeleteInterviewDialog';
import FinalAnalysis from './components/FinalAnalysis';
import InterviewInfoPanel from './components/InterviewInfoPanel';
import InterviewSidebar, { InterviewSidebarContent } from './components/InterviewSidebar';
import KnowledgeItemPicker from './components/KnowledgeItemPicker';
import PanelResizeHandle from './components/PanelResizeHandle';
import ToastNotice from './components/ToastNotice';
import WorkspaceDialog from './components/WorkspaceDialog';
import { formatInterviewDate } from './utils/formatInterviewDate';
import { removeHistorySession, shouldClearActiveSession } from './utils/sessionHistory';
import usePanelLayout from './utils/usePanelLayout';
import '../../pages/employee.css';
import './styles/workspace.css';

export default function AIInterviewStudio() {
  const [params, setParams] = useSearchParams();
  const openHistory = params.get('history') === '1';
  const { layout, resize, toggle } = usePanelLayout(openHistory && !window.matchMedia('(max-width: 1100px)').matches);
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
  const [history, setHistory] = useState({ sessions: [], loading: true, error: '' });
  const [historyRevision, setHistoryRevision] = useState(0);
  const [historyQuery, setHistoryQuery] = useState('');
  const [sessionToDelete, setSessionToDelete] = useState(null);
  const [deletingSessionId, setDeletingSessionId] = useState('');
  const [sourcePickerOpen, setSourcePickerOpen] = useState(false);
  const [historyDrawerOpen, setHistoryDrawerOpen] = useState(() => openHistory && window.matchMedia('(max-width: 1100px)').matches);
  const [infoDrawerOpen, setInfoDrawerOpen] = useState(false);
  const [sourceDetailsOpen, setSourceDetailsOpen] = useState(false);
  const [interviewDetailsOpen, setInterviewDetailsOpen] = useState(false);
  const [toast, setToast] = useState(null);
  const requestInFlight = useRef(false);
  const active = session?.session_id === sessionId ? session : null;
  const completedId = active?.status === 'completed' ? active.session_id : null;
  const questionCount = active?.messages.filter((message) => message.role === 'assistant').length || 0;

  useEffect(() => {
    if (!sessionId) return undefined;
    const controller = new AbortController();
    getSession(sessionId, controller.signal).then((saved) => {
      if (controller.signal.aborted) return;
      setSession(saved);
      setRecoveryRequired(false);
      setError('');
    }).catch((failure) => {
      if (!controller.signal.aborted) {
        setError(failure.message);
        setToast({ tone: 'error', message: failure.message });
      }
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
      if (!controller.signal.aborted) {
        setAnalysis({ record: null, loading: false, error: failure.message });
        setToast({ tone: 'error', message: failure.message });
      }
    });
    return () => controller.abort();
  }, [completedId, analysisRetry]);

  useEffect(() => {
    const controller = new AbortController();
    listSessions(controller.signal).then((sessions) => {
      if (!controller.signal.aborted) setHistory({ sessions, loading: false, error: '' });
    }).catch((failure) => {
      if (!controller.signal.aborted) {
        setHistory({ sessions: [], loading: false, error: failure.message });
      }
    });
    return () => controller.abort();
  }, [historyRevision]);

  useEffect(() => {
    if (!toast) return undefined;
    const timeout = window.setTimeout(() => setToast(null), 4200);
    return () => window.clearTimeout(timeout);
  }, [toast]);

  async function begin(item, category) {
    if (requestInFlight.current) return;
    requestInFlight.current = true;
    setBusy(true);
    setError('');
    try {
      const created = await startInterview(item.id, category);
      setSession(null);
      setLoading(true);
      setSourcePickerOpen(false);
      setHistoryDrawerOpen(false);
      setParams({ session_id: created.session_id });
      setToast({ tone: 'success', message: 'Interview started.' });
    } catch (failure) {
      setError(failure.message || 'The interview could not be started.');
      setToast({ tone: 'error', message: failure.message || 'The interview could not be started.' });
    } finally {
      requestInFlight.current = false;
      setBusy(false);
      setHistoryRevision((value) => value + 1);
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
      setToast({ tone: 'success', message: 'Response saved.' });
      return true;
    } catch (failure) {
      setError(failure.message || 'The response could not be retrieved.');
      setToast({ tone: 'error', message: failure.message || 'The response could not be retrieved.' });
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
      setHistoryRevision((value) => value + 1);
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
    setHistoryDrawerOpen(false);
    setSourcePickerOpen(true);
  }

  function selectInterview(item) {
    if (requestInFlight.current || loading) return;
    setHistoryDrawerOpen(false);
    setInfoDrawerOpen(false);
    if (item.session_id === sessionId) {
      reload();
      return;
    }
    setSession(null);
    setError('');
    setLoading(true);
    setCompletionMessage('');
    setRecoveryRequired(false);
    setAnalysis({ record: null, loading: item.status === 'completed', error: '' });
    setParams({ session_id: item.session_id });
  }

  function retryHistory() {
    setHistory({ ...history, loading: true, error: '' });
    setHistoryRevision((value) => value + 1);
  }

  async function deleteInterview() {
    if (!sessionToDelete || requestInFlight.current) return;
    const deletedId = sessionToDelete.session_id;
    requestInFlight.current = true;
    setDeletingSessionId(deletedId);
    try {
      await deleteSession(deletedId);
      setHistory((current) => ({
        ...current,
        sessions: removeHistorySession(current.sessions, deletedId),
      }));
      setSessionToDelete(null);
      if (shouldClearActiveSession(sessionId, deletedId)) {
        setSession(null);
        setParams({});
        setLoading(false);
        setError('');
        setCompletionMessage('');
        setRecoveryRequired(false);
        setAnalysis({ record: null, loading: false, error: '' });
        setInfoDrawerOpen(false);
        setHistoryDrawerOpen(false);
      }
      setToast({ tone: 'success', message: 'Interview deleted.' });
      setHistoryRevision((value) => value + 1);
    } catch (failure) {
      setToast({ tone: 'error', message: failure.message || 'The interview could not be deleted.' });
    } finally {
      requestInFlight.current = false;
      setDeletingSessionId('');
    }
  }

  function openSourceDetails() {
    setInfoDrawerOpen(false);
    setSourceDetailsOpen(true);
  }

  function openInterviewDetails() {
    setInfoDrawerOpen(false);
    setInterviewDetailsOpen(true);
  }

  const statusLabel = active?.status === 'in_progress' ? 'In progress'
    : active?.status === 'completed' ? 'Completed' : active?.status === 'failed' ? 'Failed' : '';

  return <div className={`iv2-app iv2-workspace${layout.leftCollapsed ? ' iv2-history-collapsed' : ''}`} style={{
    '--iv2-left-width': layout.leftCollapsed ? '0px' : `${layout.leftWidth}px`,
    '--iv2-right-width': layout.rightCollapsed ? '0px' : `${layout.rightWidth}px`,
    '--iv2-left-handle': layout.leftCollapsed ? '0px' : '8px',
    '--iv2-right-handle': layout.rightCollapsed ? '0px' : '8px',
  }}>
    {!layout.leftCollapsed && <InterviewSidebar history={history} selectedId={sessionId} busy={busy}
      deletingSessionId={deletingSessionId} query={historyQuery}
      onQueryChange={setHistoryQuery} onRetry={retryHistory} onNewInterview={newInterview}
      onSelect={selectInterview} onDelete={setSessionToDelete} />}
    {!layout.leftCollapsed && <PanelResizeHandle side="left" width={layout.leftWidth} onResize={resize} />}

    <main className="iv2-main">
      <header className="iv2-topbar">
        <button type="button" className="iv2-icon-button iv2-mobile-control" aria-label="Open interview history"
          aria-haspopup="dialog" onClick={() => setHistoryDrawerOpen(true)}><Menu size={19} /></button>
        <button type="button" className="iv2-icon-button iv2-desktop-control" aria-label={layout.leftCollapsed ? 'Expand interview history' : 'Collapse interview history'}
          aria-expanded={!layout.leftCollapsed} title={layout.leftCollapsed ? 'Expand interview history' : 'Collapse interview history'} onClick={() => toggle('left')}>
          {layout.leftCollapsed ? <PanelLeftOpen size={19} /> : <PanelLeftClose size={19} />}</button>
        <div className="iv2-topbar-title"><span className="iv2-eyebrow">HELIX · EMPLOYEE WORKSPACE</span>
          <strong>{active?.selected_knowledge.title || 'AI Interview Studio'}</strong></div>
        <div className="iv2-topbar-actions">
          <button type="button" className="iv2-icon-button iv2-desktop-control" aria-label={layout.rightCollapsed ? 'Expand interview information' : 'Collapse interview information'}
            aria-expanded={!layout.rightCollapsed} title={layout.rightCollapsed ? 'Expand interview information' : 'Collapse interview information'} onClick={() => toggle('right')}>
            {layout.rightCollapsed ? <PanelRightOpen size={19} /> : <PanelRightClose size={19} />}</button>
          <button type="button" className="iv2-icon-button iv2-mobile-control" aria-label="Open interview information"
            aria-haspopup="dialog" onClick={() => setInfoDrawerOpen(true)}><Info size={18} /></button>
          <button type="button" className="iv2-button iv2-topbar-new" title="New interview" onClick={newInterview} disabled={busy || loading}>
            <Plus size={16} /><span>New interview</span></button>
          <EmployeeProfileMenu placement="header" profileClassName="iv2-mobile-profile" />
        </div>
      </header>

      {sessionId ? <>
        {loading ? <section className="iv2-session-loading" role="status" aria-live="polite">
          <span className="iv2-loading-pulse" /><span>Loading saved interview...</span></section>
          : !active ? <section className="iv2-session-error" role="alert">
            <span className="iv2-error-icon">!</span><div><h1>Interview unavailable</h1><p>{error || 'This session could not be loaded.'}</p>
              <button type="button" className="iv2-button" onClick={reload}>Try again</button></div></section>
            : <>
              <section className="iv2-session-heading">
                <div><span className="iv2-eyebrow">INTERVIEW SESSION</span><h1>{active.selected_knowledge.title}</h1>
                  <p>{active.selected_knowledge.source_type} <span aria-hidden="true">·</span> {active.messages.length} messages <span aria-hidden="true">·</span> {questionCount} questions</p></div>
                <span className={`iv2-status-pill iv2-status-${active.status}`}><span className="iv2-status-dot" />{statusLabel}</span>
              </section>
              <Conversation session={active} busy={busy} error={error} completionMessage={completionMessage}
                onAnswer={answer} onReload={reload} recoveryRequired={recoveryRequired} />
              {completedId && <FinalAnalysis record={analysis.record}
                loading={analysis.loading || !analysis.record && !analysis.error}
                error={analysis.error} onRetry={() => {
                  setAnalysis({ record: null, loading: true, error: '' });
                  setAnalysisRetry((value) => value + 1);
                }} />}
            </>}
      </> : <section className="iv2-welcome-state">
        <span className="iv2-welcome-mark"><Sparkles size={25} /></span>
        <span className="iv2-eyebrow">HELIX AI INTERVIEWER</span>
        <h1>AI Interview Studio</h1>
        <p>Choose a source to begin a new interview, or open one from your history.</p>
        <button type="button" className="iv2-button iv2-primary" onClick={() => setSourcePickerOpen(true)}>
          <Plus size={17} />Start a new interview</button>
      </section>}
    </main>

    {!layout.rightCollapsed && <PanelResizeHandle side="right" width={layout.rightWidth} onResize={resize} />}
    {!layout.rightCollapsed && <InterviewInfoPanel session={active} onSourceDetails={openSourceDetails}
      onInterviewDetails={openInterviewDetails} />}

    <WorkspaceDialog open={sourcePickerOpen} title="Start a new interview" className="iv2-source-dialog"
      onClose={() => setSourcePickerOpen(false)}>
      <KnowledgeItemPicker onStart={begin} busy={busy} error={error} />
    </WorkspaceDialog>

    <WorkspaceDialog open={historyDrawerOpen} title="Interview history" className="iv2-mobile-history-dialog"
      onClose={() => setHistoryDrawerOpen(false)}>
      <InterviewSidebarContent compact history={history} selectedId={sessionId} busy={busy}
        deletingSessionId={deletingSessionId} query={historyQuery}
        onQueryChange={setHistoryQuery} onRetry={retryHistory} onNewInterview={newInterview}
        onSelect={selectInterview} onDelete={setSessionToDelete}
        onClose={() => setHistoryDrawerOpen(false)} />
    </WorkspaceDialog>

    <WorkspaceDialog open={infoDrawerOpen} title="Interview information" className="iv2-mobile-info-dialog"
      onClose={() => setInfoDrawerOpen(false)}>
      <InterviewInfoPanel session={active} onSourceDetails={openSourceDetails}
        onInterviewDetails={openInterviewDetails} />
    </WorkspaceDialog>

    <WorkspaceDialog open={sourceDetailsOpen} title="Source details" className="iv2-details-dialog"
      onClose={() => setSourceDetailsOpen(false)}>
      {active && <dl className="iv2-dialog-details">
        <div><dt>Source title</dt><dd>{active.selected_knowledge.title}</dd></div>
        <div><dt>Source type</dt><dd>{active.selected_knowledge.source_type}</dd></div>
        <div><dt>Source ID</dt><dd className="iv2-mono">{active.selected_knowledge.id}</dd></div>
      </dl>}
    </WorkspaceDialog>

    <WorkspaceDialog open={interviewDetailsOpen} title="Interview details" className="iv2-details-dialog"
      onClose={() => setInterviewDetailsOpen(false)}>
      {active && <dl className="iv2-dialog-details">
        <div><dt>Status</dt><dd>{statusLabel}</dd></div>
        <div><dt>Started</dt><dd>{formatInterviewDate(active.created_at)}</dd></div>
        <div><dt>Last activity</dt><dd>{formatInterviewDate(active.updated_at)}</dd></div>
        <div><dt>Saved messages</dt><dd>{active.messages.length}</dd></div>
        <div><dt>Interviewer questions</dt><dd>{questionCount}</dd></div>
        <div><dt>Session ID</dt><dd className="iv2-mono">{active.session_id}</dd></div>
      </dl>}
    </WorkspaceDialog>

    <DeleteInterviewDialog session={sessionToDelete} deleting={Boolean(deletingSessionId)}
      onConfirm={deleteInterview} onClose={() => {
        if (!deletingSessionId) setSessionToDelete(null);
      }} />

    <ToastNotice toast={toast} onDismiss={() => setToast(null)} />
  </div>;
}