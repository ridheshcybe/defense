import type { Severity } from '../api/types'
import { SEVERITY_LABEL } from '../api/types'
import IncidentList from '../components/IncidentList'
import LiveDot from '../components/LiveDot'
import MapView from '../components/MapView'
import { SEVERITY_COLOR } from '../lib/ui'
import { useIncidents } from '../data/useIncidents'

/** Decision maker: "What needs a decision now?" Summary counts, urgent list, PDF brief. */
export default function DecisionView() {
  const { aois, incidents, live } = useIncidents()
  const open = incidents.filter((i) => i.status === 'open' || i.status === 'acknowledged')
  const urgent = open.filter((i) => i.severity >= 3).sort((a, b) => b.severity - a.severity)
  const uncertain = open.filter((i) => i.uncertainty.total >= 0.5)
  const aoiName = (id: string) => aois.find((a) => a.id === id)?.name ?? id
  const counts = ([4, 3, 2, 1] as Severity[]).map((s) => [s, open.filter((i) => i.severity === s).length] as const)

  return (
    <div>
      <h2>Situation summary <LiveDot live={live} /></h2>
      <div className="kpis">
        <div className="kpi"><span className="n">{open.length}</span> open incidents</div>
        {counts.map(([s, n]) => (
          <div key={s} className="kpi" style={{ borderColor: SEVERITY_COLOR[s] }}><span className="n">{n}</span> {SEVERITY_LABEL[s]}</div>
        ))}
        <div className="kpi"><span className="n">{uncertain.length}</span> need verification</div>
        <button onClick={async () => (await import('../lib/pdf')).exportBrief({ aois, incidents: open, generatedAt: new Date() })}>Export PDF brief</button>
      </div>
      <div className="grid two">
        <section>
          <h3>Needs a decision (high or critical)</h3>
          <IncidentList incidents={urgent} aoiName={aoiName} />
        </section>
        <aside><MapView aois={aois} incidents={open} height={380} /></aside>
      </div>
    </div>
  )
}
