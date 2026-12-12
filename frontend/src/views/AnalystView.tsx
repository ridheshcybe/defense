import { useState } from 'react'
import type { Incident, IncidentStatus } from '../api/types'
import { SEVERITY_LABEL, typeLabel } from '../api/types'
import { useAuth } from '../auth/AuthContext'
import AoiForm from '../components/AoiForm'
import IncidentList from '../components/IncidentList'
import MapView from '../components/MapView'
import PredictForm from '../components/PredictForm'
import { ConfidencePanel } from '../components/Uncertainty'
import { useIncidents } from '../data/useIncidents'
import LiveDot from '../components/LiveDot'

/** Analyst: "Is this real, and why?" Full evidence, inference tool, AOI management. */
export default function AnalystView() {
  const { client } = useAuth()
  const { aois, incidents, error, live, replace, setAois } = useIncidents()
  const [sel, setSel] = useState<Incident | null>(null)
  const selected = sel ? incidents.find((i) => i.id === sel.id) ?? sel : null
  const aoiName = (id: string) => aois.find((a) => a.id === id)?.name ?? id

  const setStatus = async (i: Incident, s: IncidentStatus) => replace(await client.setStatus(i.id, s))

  return (
    <div className="grid two">
      <section>
        <h2>Incidents <LiveDot live={live} /></h2>
        {error && <p role="alert" className="error">{error}</p>}
        <MapView aois={aois} incidents={incidents} selectedId={selected?.id} onSelect={setSel} />
        <IncidentList incidents={incidents} selectedId={selected?.id} onSelect={setSel} onStatus={setStatus} aoiName={aoiName} />
      </section>
      <aside>
        {selected ? (
          <div className="card">
            <h3>{typeLabel(selected.incident_type)} · {SEVERITY_LABEL[selected.severity]}</h3>
            <p className="muted small">{aoiName(selected.aoi_id)} · detected {new Date(selected.detected_at).toLocaleString()}</p>
            <p>{selected.summary}</p>
            <ConfidencePanel item={selected} />
          </div>
        ) : <p className="card muted">Select an incident to see its evidence.</p>}
        <PredictForm aois={aois} />
        <AoiForm onCreated={(a) => setAois((l) => [...l, a])} />
      </aside>
    </div>
  )
}
