import type { Prediction } from '../api/types'
import { useModelStatus } from '../data/useModelStatus'
import { modelLabel, modelStatus, predictionNotes } from '../lib/model'

/** Top-bar badge: which model is answering, in every role view (T66). */
export function ModelStatusBadge() {
  const { model, loaded } = useModelStatus()
  if (!loaded) return null
  const s = modelStatus(model)
  return (
    <span className={`badge ${s.tone} model-status`} title={s.detail} aria-label={`Model: ${s.label}. ${s.detail}`}>
      Model: {s.label}
    </span>
  )
}

/** Under a prediction result: who answered, and caveats (fallback, severity rule). */
export function PredictionModelNote({ p }: { p: Prediction }) {
  const notes = predictionNotes(p)
  return (
    <div className="model-note small" aria-label="Model used">
      <p className="muted">
        Answered by <strong>{modelLabel(p.model)}</strong>
        {p.fallback && <span className="badge warn">fallback</span>}
      </p>
      {notes.map((n) => <p key={n} className={p.fallback || p.model.mock ? 'warn-text' : 'muted'}>{n}</p>)}
    </div>
  )
}
