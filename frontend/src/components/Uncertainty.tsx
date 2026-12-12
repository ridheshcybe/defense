import type { Incident, Modality, ModelRef, Prediction, Uncertainty as U } from '../api/types'
import { uncertaintyLevel } from '../lib/ui'

const MODALITY_LABEL: Record<Modality, string> = {
  HS: 'Hyperspectral', MS: 'Multispectral', RGB: 'Camera stills', VID: 'Video', TXT: 'News / text',
}

function Bar({ value, label, tone }: { value: number; label: string; tone?: string }) {
  const pct = Math.round(value * 100)
  return (
    <div className="bar-row">
      <span className="bar-label">{label}</span>
      <span className={`bar ${tone ?? ''}`} role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
        <span style={{ width: `${pct}%` }} />
      </span>
      <span className="bar-value">{pct}%</span>
    </div>
  )
}

export function UncertaintyBadge({ u }: { u: U }) {
  const lvl = uncertaintyLevel(u.total)
  return <span className={`badge ${lvl.tone}`} title={lvl.advice}>{lvl.label}</span>
}

export function MockBadge({ model }: { model: ModelRef }) {
  if (!model.mock) {
    return <span className="badge ok" title="Produced by the trained model">{model.name} v{model.version}</span>
  }
  return <span className="badge mock" title="Produced by the placeholder model, not a trained one">MOCK model</span>
}

/** Full confidence + uncertainty breakdown (T68). Works for incidents and raw predictions. */
export function ConfidencePanel({ item }: { item: Incident | Prediction }) {
  const lvl = uncertaintyLevel(item.uncertainty.total)
  const evidence = Object.entries(item.evidence) as [Modality, number][]
  return (
    <section className="confidence" aria-label="Confidence and uncertainty">
      <p className={`lvl ${lvl.tone}`}>
        <strong>{lvl.label}.</strong> {lvl.advice} <MockBadge model={item.model} />
      </p>
      <Bar value={item.confidence} label="Confidence" tone="conf" />
      <Bar value={item.uncertainty.total} label="Total uncertainty" tone={lvl.tone} />
      <details>
        <summary>Why is it uncertain?</summary>
        <Bar value={item.uncertainty.epistemic} label="Model doesn't know (epistemic)" />
        <Bar value={item.uncertainty.aleatoric} label="Data is ambiguous (aleatoric)" />
        <p className="small muted">
          Epistemic uncertainty drops with more, fresher and more varied observations.
          Aleatoric uncertainty is noise in the data itself and more data may not remove it.
        </p>
      </details>
      <h4>Evidence by source</h4>
      {evidence.length === 0 && <p className="muted small">No evidence recorded.</p>}
      {evidence.sort((a, b) => b[1] - a[1]).map(([m, w]) => <Bar key={m} value={w} label={MODALITY_LABEL[m]} />)}
    </section>
  )
}
