import type { Incident, IncidentStatus } from '../api/types'
import { SEVERITY_LABEL, typeLabel } from '../api/types'
import { SEVERITY_COLOR } from '../lib/ui'
import { MockBadge, UncertaintyBadge } from './Uncertainty'

interface Props {
  incidents: Incident[]
  selectedId?: string | null
  onSelect?: (i: Incident) => void
  onStatus?: (i: Incident, s: IncidentStatus) => void
  aoiName?: (id: string) => string
}

const NEXT: Partial<Record<IncidentStatus, IncidentStatus[]>> = {
  open: ['acknowledged', 'dismissed'],
  acknowledged: ['resolved'],
}

export default function IncidentList({ incidents, selectedId, onSelect, onStatus, aoiName }: Props) {
  if (!incidents.length) return <p className="muted">No incidents.</p>
  return (
    <table className="incidents">
      <thead>
        <tr><th>Severity</th><th>Type</th><th>Area</th><th>Confidence</th><th>Status</th>{onStatus && <th />}</tr>
      </thead>
      <tbody>
        {incidents.map((i) => (
          <tr key={i.id} className={i.id === selectedId ? 'selected' : ''} onClick={() => onSelect?.(i)}>
            <td><span className="dot" style={{ background: SEVERITY_COLOR[i.severity] }} />{SEVERITY_LABEL[i.severity]}</td>
            <td>{typeLabel(i.incident_type)} <MockBadge model={i.model} /></td>
            <td>{aoiName ? aoiName(i.aoi_id) : i.aoi_id}</td>
            <td>{Math.round(i.confidence * 100)}% <UncertaintyBadge u={i.uncertainty} /></td>
            <td>{i.status}</td>
            {onStatus && (
              <td>
                {(NEXT[i.status] ?? []).map((s) => (
                  <button key={s} className="small" onClick={(e) => { e.stopPropagation(); onStatus(i, s) }}>
                    {s === 'acknowledged' ? 'Acknowledge' : s === 'resolved' ? 'Resolve' : 'Dismiss'}
                  </button>
                ))}
              </td>
            )}
          </tr>
        ))}
      </tbody>
    </table>
  )
}
