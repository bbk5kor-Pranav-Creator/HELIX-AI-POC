import { useEffect, useState } from 'react';
import { listSessions } from '../api';

export default function useInterviewAnalytics() {
  const [state, setState] = useState({ sessions: [], loading: true, error: '' });
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    listSessions(controller.signal).then((sessions) => {
      if (!controller.signal.aborted) setState({ sessions, loading: false, error: '' });
    }).catch((failure) => {
      if (!controller.signal.aborted) setState({ sessions: [], loading: false, error: failure.message || 'Please try again.' });
    });
    return () => controller.abort();
  }, [revision]);

  function retry() {
    setState({ sessions: [], loading: true, error: '' });
    setRevision((value) => value + 1);
  }

  return { state, retry };
}