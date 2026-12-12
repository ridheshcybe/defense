import { useState, type FormEvent } from 'react'
import { ApiError } from '../api/client'
import type { AOI, Modality, Observation, Prediction } from '../api/types'
import { useAuth } from '../auth/AuthContext'
import { ConfidencePanel } from './Uncertainty'
import { PredictionModelNote } from './ModelStatus'
import { typeLabel, SEVERITY_LABEL } from '../api/types'

const MODALITIES: Modality[] = ['HS', 'MS', 'RGB', 'VID', 'TXT']

/** Analyst tool: run the inference endpoint on a set of observations. */
export default function PredictForm({ aois }: { aois: AOI[] }) {
  const { client } = useAuth()
  const [aoiId, setAoiId] = useState('')
  const [mods, setMods] = useState<Modality[]>(['MS'])
  const [hoursAgo, setHoursAgo] = useState(2)
  const [text, setText] = useState('')
  const [tile, setTile] = useState('')
  const [result, setResult] = useState<Prediction | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const toggle = (m: Modality) => setMods((s) => (s.includes(m) ? s.filter((x) => x !== m) : [...s, m]))

  async function submit(e: FormEvent) {
    e.preventDefault()
    const target = aoiId || aois[0]?.id
    if (!target || !mods.length) return
    const at = new Date(Date.now() - hoursAgo * 3600_000).toISOString()
    const observations: Observation[] = mods.map((m) => ({
      modality: m, captured_at: at, ...(m === 'TXT' ? { text } : {}),
      ...((m === 'HS' || m === 'MS') && tile.trim() ? { uri: tile.trim() } : {}),
    }))
    setBusy(true); setError(null)
    try {
      setResult(await client.predict({ aoi_id: target, observations }))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Prediction failed')
    } finally { setBusy(false) }
  }

  return (
    <form onSubmit={submit} className="card" aria-label="Run inference">
      <h3>Run inference</h3>
      <label>Area
        <select value={aoiId} onChange={(e) => setAoiId(e.target.value)}>
          {aois.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </select>
      </label>
      <fieldset>
        <legend>Observations</legend>
        {MODALITIES.map((m) => (
          <label key={m} className="inline">
            <input type="checkbox" checked={mods.includes(m)} onChange={() => toggle(m)} /> {m}
          </label>
        ))}
      </fieldset>
      <label>Captured (hours ago)
        <input type="number" min={0} max={2000} value={hoursAgo} onChange={(e) => setHoursAgo(Number(e.target.value))} />
      </label>
      {mods.includes('TXT') && (
        <label>News text
          <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} placeholder="e.g. smoke reported near the lake" />
        </label>
      )}
      {(mods.includes('HS') || mods.includes('MS')) && (
        <label>Tile path for HS/MS (optional)
          <input value={tile} onChange={(e) => setTile(e.target.value)} placeholder="e.g. sen2fire/tiles/sen2fire_scene3_patch_1_1_r00000_c00000.npz" />
          <span className="small muted">A preprocessed tile on the server. Without one, the trained model has nothing to read and the placeholder answers.</span>
        </label>
      )}
      <button type="submit" disabled={busy || !mods.length}>{busy ? 'Running…' : 'Predict'}</button>
      {error && <p role="alert" className="error">{error}</p>}
      {result && (
        <div className="result">
          <p>
            <strong>{typeLabel(result.incident_type)}</strong> · severity {SEVERITY_LABEL[result.severity]} ·{' '}
            {result.latency_ms.toFixed(1)} ms
            {result.incident_id && <> · recorded as {result.incident_id}</>}
          </p>
          <PredictionModelNote p={result} />
          <ConfidencePanel item={result} />
        </div>
      )}
    </form>
  )
}
