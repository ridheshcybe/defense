import { useState } from 'react'
import type { Incident, IncidentStatus } from '../api/types'
import { SEVERITY_LABEL, typeLabel } from '../api/types'
import { useAuth } from '../auth/AuthContext'
import IncidentList from '../components/IncidentList'
import LiveDot from '../components/LiveDot'
import MapView from '../components/MapView'
import { uncertaintyLevel } from '../lib/ui'
import { useIncidents } from '../data/useIncidents'

/** Field responder: "Where do I go and what do I expect?" Assigned areas only, worst first. */
export default function ResponderView() {
  const { client } = useAuth()
  const { aois, incidents, live, replace } = useIncidents()
  const [sel, setSel] = useState<Incident | null>(null)
  const active = incidents
    .filter((i) => i.status === 'open' || i.status === 'acknowledged')
    .sort((a, b) => b.severity - a.severity || b.detected_at.localeCompare(a.detected_at))
  const top = active[0]
  const aoiName = (id: string) => aois.find((a) => a.id === id)?.name ?? id
  const setStatus = async (i: Incident, s: IncidentStatus) => replace(await client.setStatus(i.id, s))

  return (
    <div className="grid two">
      <section>
        <h2>My active incidents <LiveDot live={live} /></h2>
        {top ? (
          <div className="card priority">
            <p className="small muted">Highest priority</p>
            <h3>{typeLabel(top.incident_type)} · {SEVERITY_LABEL[top.severity]}</h3>
            <p>{aoiName(top.aoi_id)} · {top.location[1].toFixed(4)}, {top.location[0].toFixed(4)}</p>
            <p><strong>{uncertaintyLevel(top.uncertainty.total).label}:</strong> {uncertaintyLevel(top.uncertainty.total).advice}</p>
          </div>
        ) : <p className="card">Nothing active in your areas.</p>}
        <IncidentList incidents={active} selectedId={sel?.id} onSelect={setSel} onStatus={setStatus} aoiName={aoiName} />
      </section>
      <aside>
        <MapView aois={aois} incidents={active} selectedId={sel?.id} onSelect={setSel} height={520} />
      </aside>
    </div>
  )
}
