import { AlertCircle, CheckCircle2, LoaderCircle, RefreshCw } from 'lucide-react';

const SECTIONS = [
  ['process_understanding', 'Process Understanding'],
  ['roles_and_responsibilities', 'Roles and Responsibilities'],
  ['process_execution', 'Process Execution'],
  ['exceptions_and_challenges', 'Exceptions and Challenges'],
  ['knowledge_gaps', 'Knowledge Gaps'],
  ['document_vs_practice', 'Document vs. Practice'],
  ['recommendations', 'Recommendations'],
];
const LABELS = {
  documented_fact: 'Documented fact', employee_reported: 'Employee-reported practice',
  inference: 'Inference', unknown_or_unverified: 'Unknown or unverified',
};

function Finding({ finding, evidence }) {
  return <div className={`iv2-finding iv2-finding-${finding.classification}`}>
    <div className="iv2-finding-labels"><span className="iv2-classification">{LABELS[finding.classification]}</span>
      {finding.verification_required && <span className="iv2-verification"><AlertCircle size={14} />Verification required</span>}</div>
    <p>{finding.statement}</p>
    {finding.evidence_ids.length > 0 && <div className="iv2-citations">{finding.evidence_ids.map((id) => {
      const index = evidence.findIndex((item) => item.id === id);
      return index < 0 ? null : <a key={id} href={`#iv2-evidence-${index}`}>Evidence {index + 1}</a>;
    })}</div>}
  </div>;
}

export default function FinalAnalysis({ record, loading, error, onRetry }) {
  const result = record?.analysis;
  return <section className="iv2-analysis" aria-labelledby="iv2-analysis-heading" aria-busy={loading}>
    <header className="iv2-section-heading"><div><span className="iv2-label">Completed interview</span><h2 id="iv2-analysis-heading">Final analysis</h2></div>
      {record && <span className="iv2-saved"><CheckCircle2 size={16} />Saved</span>}</header>
    {loading && <p className="iv2-state" role="status"><LoaderCircle size={19} className="iv2-spin" />Preparing evidence-based analysis...</p>}
    {error && <div className="iv2-alert" role="alert"><p>{error}</p><button className="iv2-button" type="button" onClick={onRetry} disabled={loading}><RefreshCw size={16} />Retry analysis</button></div>}
    {result && <>
      <section className="iv2-analysis-section"><h3>Executive Summary</h3><Finding finding={result.executive_summary} evidence={result.evidence} /></section>
      {SECTIONS.map(([key, title]) => <section key={key} className="iv2-analysis-section"><h3>{title}</h3>
        {result[key].map((finding, index) => <Finding key={index} finding={finding} evidence={result.evidence} />)}</section>)}
      <section className="iv2-analysis-section"><h3>Evidence</h3>
        {!result.evidence.length && <p className="iv2-muted">No supporting quotations were available.</p>}
        {result.evidence.map((item, index) => <article key={item.id} id={`iv2-evidence-${index}`} className={`iv2-evidence iv2-evidence-${item.source}`}>
          <strong>Evidence {index + 1}</strong><span>{item.source === 'knowledge_document' ? 'Knowledge document' : 'Employee response'}</span>
          <blockquote>{item.quote}</blockquote>
          {item.source === 'employee_response' && <a href={`#iv2-message-${item.sequence_number}`}>View response in conversation</a>}
        </article>)}
      </section>
    </>}
  </section>;
}