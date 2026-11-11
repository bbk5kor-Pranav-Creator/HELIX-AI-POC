import { useEffect, useState } from 'react';
import { ArrowRight, FileText, Globe, LoaderCircle, Mic, RefreshCw, Type, Video } from 'lucide-react';
import { listKnowledge, SOURCE_CATEGORIES } from '../api';

const ICONS = { 'Plain Text': Type, 'Public URL': Globe, Audio: Mic, Video, Docs: FileText };

function itemDetails(item) {
  const metadata = item.metadata || {};
  const date = new Date(item.created_at);
  return [
    metadata.original_filename || metadata.page_title || metadata.source_url,
    metadata.format?.toUpperCase(),
    Number.isNaN(date.getTime()) ? null : date.toLocaleDateString(),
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
    <section className="iv2-picker" aria-labelledby="iv2-source-heading">
      <h2 id="iv2-source-heading">Knowledge source</h2>
      <div className="iv2-source-tiles" role="group" aria-label="Source category">
        {SOURCE_CATEGORIES.map((name) => {
          const Icon = ICONS[name];
          return <button key={name} type="button" className={`iv2-source-tile${category === name ? ' is-selected' : ''}`}
            aria-pressed={category === name} disabled={busy} onClick={() => chooseCategory(name)}>
            <Icon size={23} aria-hidden="true" /><span>{name}</span>
          </button>;
        })}
      </div>
      <div className="iv2-list-heading"><h3>{category}</h3><span>{loadState.loading ? 'Loading' : `${items.length} items`}</span></div>
      {loadState.loading ? <p className="iv2-state" role="status"><LoaderCircle size={18} className="iv2-spin" />Loading knowledge items...</p>
        : loadState.error ? <div className="iv2-alert" role="alert"><p>{loadState.error}</p>
          <button type="button" className="iv2-button" onClick={() => { setLoadState({ loading: true, error: '' }); setRetry(retry + 1); }}><RefreshCw size={15} />Retry</button></div>
          : !items.length ? <p className="iv2-state">No eligible {category.toLowerCase()} items are available.</p>
            : <fieldset className="iv2-items" disabled={busy}><legend className="iv2-sr-only">Select one knowledge item</legend>
              {items.map((item) => <label key={item.id} className={`iv2-item${selectedId === item.id ? ' is-selected' : ''}`}>
                <input type="radio" name="knowledge-item" value={item.id} checked={selectedId === item.id} onChange={() => setSelectedId(item.id)} />
                <span><strong>{item.title}</strong><small>{itemDetails(item)}</small></span>
              </label>)}
            </fieldset>}
      {error && <p className="iv2-alert" role="alert">{error}</p>}
      <footer className="iv2-selection-footer">
        <div><span className="iv2-label">Selected item</span><strong>{selected?.title || 'None selected'}</strong></div>
        <button type="button" className="iv2-button iv2-primary" disabled={busy || !selected || loadState.loading || Boolean(loadState.error)}
          onClick={() => onStart(selected, category)}>{busy ? <LoaderCircle size={17} className="iv2-spin" /> : <ArrowRight size={17} />}{busy ? 'Starting interview...' : 'Start interview'}</button>
      </footer>
    </section>
  );
}