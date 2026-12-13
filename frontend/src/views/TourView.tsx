import { useEffect, useState } from 'react'
import { ApiError } from '../api/client'
import type { DemoScenario, Prediction } from '../api/types'
import { typeLabel } from '../api/types'
import { can, useAuth } from '../auth/AuthContext'
import { useModelStatus } from '../data/useModelStatus'
import { modelStatus } from '../lib/model'
import { STAGES, STATUS_LABEL, type Stage } from '../lib/tour'
import { uncertaintyLevel } from '../lib/ui'

const MOD_NAME: Record<string, string> = { HS: 'hyperspectral', MS: 'multispectral', RGB: 'webcam', VID: 'video', TXT: 'news' }
const ago = (h: number) => (h < 48 ? `${h} h ago` : `${Math.round(h / 24)} days ago`)

/** Clickable pipeline: row 1 left to right (stages 1-4), row 2 right to left (5-8). */
export function Pipeline({ selected, onSelect }: { selected: number; onSelect: (n: number) => void }) {
  const rows = [STAGES.slice(0, 4), STAGES.slice(4, 8).reverse()]
  return (
    <div className="pipeline" role="group" aria-label="System pipeline">
      {rows.map((row, r) => (
        <div key={r} className={`pipe-row ${r === 1 ? 'back' : ''}`}>
          {row.map((s) => (
            <button key={s.n} className={`stage ${s.status} ${selected === s.n ? 'sel' : ''}`}
              onClick={() => onSelect(s.n)} aria-pressed={selected === s.n}>
              <span className="stage-n">{s.n}</span>
              <strong>{s.title}</strong>
              <span className="small">{s.short}</span>
            </button>
          ))}
        </div>
      ))}
    </div>
  )
}

function StageDetail({ s }: { s: Stage }) {
  return (
    <section className="card" aria-label={`Stage ${s.n}: ${s.title}`}>
      <h3>{s.n}. {s.title} <span className={`badge ${s.status === 'working' ? 'ok' : 'warn'}`}>{STATUS_LABEL[s.status]}</span></h3>
      <p>{s.plain}</p>
      <ul>{s.details.map((d) => <li key={d}>{d}</li>)}</ul>
      <p className="small muted">{s.statusNote} · Code: <code>{s.where}</code></p>
    </section>
  )
}

type Run = { pred?: Prediction; error?: string; busy?: boolean }

function DemoPlayer() {
  const { client, user } = useAuth()
  const [scenarios, setScenarios] = useState<DemoScenario[] | null>(null)
  const [unavailable, setUnavailable] = useState(false)
  const [runs, setRuns] = useState<Record<string, Run>>({})
  const [playing, setPlaying] = useState(false)
  const allowed = !!user && can.predict(user.role)

  useEffect(() => {
    client.demoScenarios().then(setScenarios).catch(() => setUnavailable(true))
  }, [client])

  async function run(s: DemoScenario) {
    setRuns((r) => ({ ...r, [s.id]: { busy: true } }))
    try {
      const pred = await client.predict(s.request)
      setRuns((r) => ({ ...r, [s.id]: { pred } }))
    } catch (e) {
      setRuns((r) => ({ ...r, [s.id]: { error: e instanceof ApiError ? e.message : 'failed' } }))
    }
  }

  async function playAll() {
    if (!scenarios) return
    setPlaying(true)
    for (const s of scenarios) {
      await run(s)
      await new Promise((ok) => setTimeout(ok, 1500))
    }
    setPlaying(false)
  }

  async function reset() {
    await client.demoReset()
    setRuns({})
  }

  if (unavailable) {
    return (
      <section className="card" aria-label="Live demo">
        <h3>Live demo</h3>
        <p className="muted">Demo scenarios are not enabled on this server. Start the demo with
          {' '}<code>scripts\demo.ps1</code> (see docs/DEMO.md).</p>
      </section>
    )
  }
  return (
    <section className="card" aria-label="Live demo">
      <h3>Live demo</h3>
      <p className="small">
        Each scenario sends real requests through the whole running system: API, model, uncertainty, alert,
        live push. The model is a <strong>synthetic demo model</strong> (trained in a minute on made-up data) that shows
        how the system behaves; it is not the trained model and its answers are not real detections.
        Open a second window signed in as <code>responder</code> or <code>manager</code> to watch alerts arrive.
      </p>
      {allowed ? (
        <p>
          <button onClick={playAll} disabled={playing || !scenarios}>{playing ? 'Playing…' : 'Play all scenarios'}</button>
          <button className="link" onClick={reset} disabled={playing}>Reset demo data</button>
        </p>
      ) : <p className="small muted">Sign in as analyst or admin to run scenarios.</p>}
      {!scenarios && <p className="muted">Loading scenarios…</p>}
      <ol className="scenarios">
        {scenarios?.map((s) => {
          const r = runs[s.id]
          const lvl = r?.pred && uncertaintyLevel(r.pred.uncertainty.total)
          return (
            <li key={s.id} className="card scenario">
              <div className="scenario-head">
                <strong>{s.title}</strong>
                {allowed && <button className="small" onClick={() => run(s)} disabled={playing || r?.busy}>Run</button>}
              </div>
              <p className="small">{s.story}</p>
              <p className="small muted">Sends: {s.summary.map((o) => `${MOD_NAME[o.modality]} (${ago(o.hours_ago)})`).join(', ')}</p>
              {r?.busy && <p className="small">Running…</p>}
              {r?.error && <p role="alert" className="error">{r.error}</p>}
              {r?.pred && lvl && (
                <p className="result-line" aria-label={`Result of ${s.title}`}>
                  <strong>{typeLabel(r.pred.incident_type)}</strong> · {Math.round(r.pred.confidence * 100)}% ·{' '}
                  <span className={`badge ${lvl.tone}`}>{lvl.label}</span> ·{' '}
                  {r.pred.incident_id
                    ? <span className="badge bad">Alert raised: {r.pred.incident_id}</span>
                    : <span className="badge">No alert</span>}
                  {' '}<span className="small muted">{r.pred.latency_ms.toFixed(0)} ms</span>
                </p>
              )}
            </li>
          )
        })}
      </ol>
    </section>
  )
}

/** "How it works": the whole system on one page, with a live demo (prototype for showing people). */
export default function TourView() {
  const [sel, setSel] = useState(1)
  const { model, loaded } = useModelStatus()
  const ms = modelStatus(model)
  const stage = STAGES.find((s) => s.n === sel) ?? STAGES[0]
  return (
    <div className="tour">
      <h2>How SentinelFusion works</h2>
      <p className="muted">From public satellite data to an alert on a responder's map, with an honest statement of
        how sure the system is. Click a stage to read about it.</p>
      <Pipeline selected={sel} onSelect={setSel} />
      <p className="small legend"><span className="dot working" /> working now <span className="dot waiting" /> code ready,
        GPU training pending</p>
      <div className="grid two">
        <div>
          <StageDetail s={stage} />
          {loaded && (
            <section className="card" aria-label="What is running right now">
              <h3>Running right now</h3>
              <p>Model: <span className={`badge ${ms.tone}`}>{ms.label}</span></p>
              <p className="small muted">{ms.detail}</p>
            </section>
          )}
        </div>
        <DemoPlayer />
      </div>
    </div>
  )
}
