import type { ModelInfo, ModelRef, Prediction } from '../api/types'

export type Tone = 'ok' | 'warn' | 'bad'

/** One-line status of the model the API is serving (from GET /api/models). */
export function modelStatus(m: ModelInfo | null): { label: string; tone: Tone; detail: string } {
  if (!m) return { label: 'Model status unknown', tone: 'warn', detail: 'Could not reach /api/models.' }
  if (m.mock) {
    return { label: 'Placeholder model', tone: 'warn',
      detail: 'Answers come from a deterministic placeholder, not a trained model. Do not act on them.' }
  }
  if (m.data === 'synthetic') {
    return { label: `${m.name} v${m.version} · synthetic data`, tone: 'bad',
      detail: 'Trained on synthetic data as a pipeline check only. Predictions are not meaningful.' }
  }
  return { label: `${m.name} v${m.version}`, tone: 'ok',
    detail: `Trained model${m.created_at ? ` registered ${new Date(m.created_at).toLocaleDateString()}` : ''}.` }
}

export function modelLabel(r: ModelRef): string {
  return r.mock ? 'placeholder model' : `${r.name} v${r.version}`
}

/** Notes to show under a prediction so nobody over-trusts it. */
export function predictionNotes(p: Prediction): string[] {
  const notes: string[] = []
  if (p.fallback) {
    notes.push('The trained model could not use these observations, so the placeholder model answered. ' +
      'It needs a precomputed embedding or a hyperspectral/multispectral tile; text, camera and video are not trained yet.')
  } else if (p.model.mock) {
    notes.push('Answered by the placeholder model, not a trained one.')
  } else if (p.incident_type !== 'none') {
    notes.push('Severity is a rule based on confidence and uncertainty, not a learned estimate (no severity labels exist yet).')
  }
  return notes
}
