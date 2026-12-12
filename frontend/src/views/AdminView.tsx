import { useEffect, useState } from 'react'
import type { ModelInfo } from '../api/types'
import { useAuth } from '../auth/AuthContext'
import AoiForm from '../components/AoiForm'
import IncidentList from '../components/IncidentList'
import LiveDot from '../components/LiveDot'
import { useIncidents } from '../data/useIncidents'

/** Admin: "Is the system healthy?" API health, model registry, areas, all incidents. */
export default function AdminView() {
  const { client } = useAuth()
  const { aois, incidents, live, setAois } = useIncidents()
  const [health, setHealth] = useState<string>('checking…')
  const [models, setModels] = useState<ModelInfo[]>([])

  useEffect(() => {
    client.health().then((h) => setHealth(`${h.status} (v${h.version})`)).catch(() => setHealth('unreachable'))
    client.models().then(setModels).catch(() => setModels([]))
  }, [client])

  return (
    <div className="grid two">
      <section>
        <h2>System</h2>
        <div className="card">
          <p>API: <strong>{health}</strong></p>
          <p>Live updates: <LiveDot live={live} /></p>
        </div>
        <h3>Models</h3>
        <table className="incidents">
          <thead><tr><th>Name</th><th>Version</th><th>Trained on</th><th>Mock</th></tr></thead>
          <tbody>
            {models.map((m) => (
              <tr key={m.name + m.version}><td>{m.name}</td><td>{m.version}</td><td>{m.data}</td><td>{m.mock ? 'yes' : 'no'}</td></tr>
            ))}
          </tbody>
        </table>
        <h3>All incidents ({incidents.length})</h3>
        <IncidentList incidents={incidents} aoiName={(id) => aois.find((a) => a.id === id)?.name ?? id} />
      </section>
      <aside>
        <h3>Areas ({aois.length})</h3>
        <ul>{aois.map((a) => <li key={a.id}>{a.name} <span className="muted small">[{a.bbox.join(', ')}]</span></li>)}</ul>
        <AoiForm onCreated={(a) => setAois((l) => [...l, a])} />
      </aside>
    </div>
  )
}
