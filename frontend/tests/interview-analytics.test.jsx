import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import EmployeeDashboardAnalytics from '../src/pages/EmployeeDashboardAnalytics';
import AIInterviewStudio from '../src/features/interview/AIInterviewStudio';

const sessions = [
  { session_id: 'session-1', source_title: 'First source', source_type: 'Docs', status: 'completed', created_at: '2026-01-01T10:00:00Z', updated_at: '2026-01-01T10:00:00Z', message_count: 2 },
  { session_id: 'session-4', source_title: 'Fourth source', source_type: 'Video', status: 'in_progress', created_at: '2026-01-01T10:00:00Z', updated_at: '2026-01-04T10:00:00Z', message_count: 5 },
  { session_id: 'session-6', source_title: 'Sixth source', source_type: 'Audio', status: 'failed', created_at: '2026-01-01T10:00:00Z', updated_at: '2026-01-06T10:00:00Z', message_count: 1 },
  { session_id: 'session-2', source_title: 'Second source', source_type: 'Docs', status: 'completed', created_at: '2026-01-01T10:00:00Z', updated_at: '2026-01-02T10:00:00Z', message_count: 4 },
  { session_id: 'session-5', source_title: 'Fifth source', source_type: 'Plain Text', status: 'in_progress', created_at: '2026-01-01T10:00:00Z', updated_at: '2026-01-05T10:00:00Z', message_count: 3 },
  { session_id: 'session-3', source_title: 'Third source', source_type: 'Public URL', status: 'completed', created_at: '2026-01-01T10:00:00Z', updated_at: '2026-01-03T10:00:00Z', message_count: 8 },
];

function response(data) {
  return { ok: true, json: async () => ({ sessions: data }) };
}

function Studio() {
  const location = useLocation();
  const navigate = useNavigate();
  return <div><span>Studio location: {location.search}</span>
    <button type="button" onClick={() => navigate('/employee/dashboard')}>Back to dashboard</button></div>;
}

function renderDashboard() {
  return render(<MemoryRouter initialEntries={['/employee/dashboard']}><Routes>
    <Route path="/employee/dashboard" element={<EmployeeDashboardAnalytics />} />
    <Route path="/employee/studio/ai-interview" element={<Studio />} />
  </Routes></MemoryRouter>);
}

beforeEach(() => {
  sessionStorage.setItem('helix.employeeSession', JSON.stringify({ role: 'Employee', email: 'employee@example.test', accessToken: 'test-token' }));
});

afterEach(() => {
  cleanup();
  sessionStorage.clear();
  localStorage.clear();
  delete HTMLDialogElement.prototype.showModal;
  delete HTMLDialogElement.prototype.close;
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('interview dashboard analytics', () => {
  it('displays real counts for mixed statuses using the authenticated API', async () => {
    const fetch = vi.fn().mockResolvedValue(response(sessions));
    vi.stubGlobal('fetch', fetch);
    renderDashboard();
    expect(screen.getByRole('status').textContent).toBe('Loading interviews...');
    const summary = await screen.findByLabelText('Interview status counts');
    expect(within(summary).getByText('3').parentElement.textContent).toContain('Completed');
    expect(within(summary).getByText('2').parentElement.textContent).toContain('In progress');
    expect(within(summary).getByText('1').parentElement.textContent).toContain('Failed');
    const metric = screen.getByText('AI INTERVIEWS').closest('article');
    expect(within(metric).getByText('6')).toBeTruthy();
    expect(fetch.mock.calls[0][0]).toBe('/api/interview/v2/sessions');
    expect(fetch.mock.calls[0][1].headers.Authorization).toBe('Bearer test-token');
  });

  it('shows the empty state only after an empty history loads', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response([])));
    renderDashboard();
    expect(await screen.findByText('No interview sessions yet')).toBeTruthy();
    expect(within(screen.getByText('AI INTERVIEWS').closest('article')).getByText('0')).toBeTruthy();
    expect(within(screen.getByLabelText('Interview status counts')).getAllByText('0')).toHaveLength(3);
    expect(screen.queryByText('Recent Interview Activity')).toBeNull();
  });

  it('shows an error without a false zero and retries successfully', async () => {
    const fetch = vi.fn().mockRejectedValueOnce(new Error('Network unavailable')).mockResolvedValueOnce(response(sessions));
    vi.stubGlobal('fetch', fetch);
    renderDashboard();
    expect((await screen.findByRole('alert')).textContent).toContain('Network unavailable');
    expect(within(screen.getByText('AI INTERVIEWS').closest('article')).getByText('—')).toBeTruthy();
    expect(screen.queryByText('No interview sessions yet')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('Recent Interview Activity')).toBeTruthy();
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it('shows the five most recently updated sessions in descending order', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(sessions)));
    renderDashboard();
    await screen.findByText('Recent Interview Activity');
    const rows = screen.getAllByRole('listitem');
    expect(rows.map((row) => row.querySelector('strong').textContent)).toEqual([
      'Sixth source', 'Fifth source', 'Fourth source', 'Third source', 'Second source',
    ]);
    expect(rows[0].textContent).toContain('Audio');
    expect(rows[0].textContent).toContain('Failed');
    expect(rows[0].textContent).toContain('1 message');
    expect(rows[0].textContent).toContain('2026');
  });

  it('opens the exact existing interview and provides View All navigation', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(sessions)));
    renderDashboard();
    fireEvent.click(await screen.findByRole('button', { name: 'Open interview: Fifth source' }));
    expect(screen.getByText('Studio location: ?session_id=session-5')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Back to dashboard' }));
    fireEvent.click(await screen.findByRole('button', { name: 'View All' }));
    expect(screen.getByText('Studio location: ?history=1')).toBeTruthy();
  });

  it('refreshes sessions when returning from the Studio', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(response(sessions)).mockResolvedValueOnce(response([]));
    vi.stubGlobal('fetch', fetch);
    renderDashboard();
    fireEvent.click(await screen.findByRole('button', { name: 'View All' }));
    fireEvent.click(screen.getByRole('button', { name: 'Back to dashboard' }));
    expect(await screen.findByText('No interview sessions yet')).toBeTruthy();
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it('aborts an in-flight request on unmount', async () => {
    const fetch = vi.fn().mockReturnValue(new Promise(() => {}));
    vi.stubGlobal('fetch', fetch);
    const view = renderDashboard();
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    const signal = fetch.mock.calls[0][1].signal;
    expect(signal.aborted).toBe(false);
    view.unmount();
    expect(signal.aborted).toBe(true);
  });

  it('opens the Studio history drawer on smaller screens', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response([])));
    vi.stubGlobal('matchMedia', vi.fn().mockReturnValue({ matches: true }));
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', { configurable: true, value() { this.setAttribute('open', ''); } });
    Object.defineProperty(HTMLDialogElement.prototype, 'close', { configurable: true, value() { this.removeAttribute('open'); } });
    render(<MemoryRouter initialEntries={['/employee/studio/ai-interview?history=1']}><Routes>
      <Route path="/employee/studio/ai-interview" element={<AIInterviewStudio />} />
    </Routes></MemoryRouter>);
    await waitFor(() => expect(screen.getByRole('dialog', { name: 'Interview history' }).open).toBe(true));
  });

  it('expands collapsed Studio history on desktop', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response([])));
    vi.stubGlobal('matchMedia', vi.fn().mockReturnValue({ matches: false }));
    localStorage.setItem('helix-interview-panels', JSON.stringify({ leftCollapsed: true }));
    render(<MemoryRouter initialEntries={['/employee/studio/ai-interview?history=1']}><Routes>
      <Route path="/employee/studio/ai-interview" element={<AIInterviewStudio />} />
    </Routes></MemoryRouter>);
    expect(await screen.findByRole('button', { name: 'Collapse interview history' })).toBeTruthy();
  });
});