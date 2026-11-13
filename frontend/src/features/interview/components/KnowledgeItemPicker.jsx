import { useEffect, useState } from 'react';
import { ArrowRight, FileText, Globe, LoaderCircle, Mic, RefreshCw, Type, Video } from 'lucide-react';
import { listKnowledge, SOURCE_CATEGORIES } from '../api';
import { formatInterviewDate } from '../utils/formatInterviewDate';

const ICONS = { 'Plain Text': Type, 'Public URL': Globe, Audio: Mic, Video, Docs: FileText };

function itemDetails(item) {
  const metadata = item.metadata || {};
  return [
    metadata.original_filename || metadata.page_title || metadata.source_url,
    metadata.format?.toUpperCase(),
    item.created_at ? formatInterviewDate(item.created_at, { dateStyle: 'medium' }) : null,
  ].filter(Boolean).join(' · ');
}

export default function KnowledgeItemPicker({ onStart, busy, error }) {
  const [category, setCategory] = useState('Plain Text');
  const [items, setItems] = useState([]);
  const [selectedId, setSelectedId] = useState('');
  const [loadState, setLoadState] = useState({ loading: true, error: '' });
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    listKnowledge(category, controller.signal).then((result) => {
      if (controller.signal.aborted) return;
      setItems(result);
      setLoadState({ loading: false, error: '' });
    }).catch((failure) => {
      if (!controller.signal.aborted) setLoadState({ loading: false, error: failure.message });
    });
    return () => controller.abort();
  }, [category, retry]);

  function chooseCategory(nextCategory) {
    if (category === nextCategory) return;
    setCategory(nextCategory);
    setItems([]);
    setSelectedId('');
    setLoadState({ loading: true, error: '' });
  }

  const selected = items.find((item) => item.id === selectedId);
  return (
    <section className="iv2-picker" aria-label="Choose an interview source">
      <div className="iv2-picker-intro"><span className="iv2-eyebrow">ONE SOURCE · ONE CONVERSATION</span>
        <p>Select the source for this interview.</p></div>
      <div className="iv2-source-tiles" role="group" aria-label="Source category">
        {SOURCE_CATEGORIES.map((name) => {
          const Icon = ICONS[name];
          return <button key={name} type="button" className={`iv2-source-tile${category === name ? ' is-selected' : ''}`}
            aria-pressed={category === name} disabled={busy} onClick={() => chooseCategory(name)}>
            <Icon size={19} aria-hidden="true" /><span>{name}</span>
          </button>;
        })}
      </div>
      <div className="iv2-picker-list-heading"><div><span className="iv2-eyebrow">AVAILABLE SOURCES</span><h3>{category}</h3></div>
        <span>{loadState.loading ? 'Loading' : `${items.length} ${items.length === 1 ? 'source' : 'sources'}`}</span></div>
      {loadState.loading ? <p className="iv2-picker-state" role="status"><LoaderCircle size={18} className="iv2-spin" />Loading eligible sources...</p>
        : loadState.error ? <div className="iv2-picker-error" role="alert"><p>{loadState.error}</p>
          <button type="button" className="iv2-button" onClick={() => { setLoadState({ loading: true, error: '' }); setRetry(retry + 1); }}><RefreshCw size={15} />Retry</button></div>
          : !items.length ? <p className="iv2-picker-state">No eligible {category.toLowerCase()} sources are available.</p>
            : <fieldset className="iv2-items" disabled={busy}><legend className="iv2-sr-only">Select one knowledge source</legend>
              {items.map((item) => <label key={item.id} className={`iv2-item${selectedId === item.id ? ' is-selected' : ''}`}>
                <input type="radio" name="knowledge-item" value={item.id} checked={selectedId === item.id} onChange={() => setSelectedId(item.id)} />
                <span className="iv2-item-icon"><FileText size={17} aria-hidden="true" /></span>
                <span className="iv2-item-copy"><strong>{item.title}</strong><small>{itemDetails(item)}</small></span>
                {selectedId === item.id && <span className="iv2-selected-label">Selected</span>}
              </label>)}
            </fieldset>}
      {error && <p className="iv2-inline-error" role="alert">{error}</p>}
      <footer className="iv2-selection-footer">
        <div><span className="iv2-eyebrow">SELECTED SOURCE</span><strong>{selected?.title || 'Choose a source'}</strong></div>
        <button type="button" className="iv2-button iv2-primary" disabled={busy || !selected || loadState.loading || Boolean(loadState.error)}
          onClick={() => onStart(selected, category)}>{busy ? <LoaderCircle size={17} className="iv2-spin" /> : <ArrowRight size={17} />}{busy ? 'Starting...' : 'Start interview'}</button>
      </footer>
    </section>
  );
}