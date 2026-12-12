import 'leaflet/dist/leaflet.css'
import { Circle, CircleMarker, MapContainer, Rectangle, TileLayer, Tooltip } from 'react-leaflet'
import type { AOI, Incident } from '../api/types'
import { SEVERITY_LABEL, typeLabel } from '../api/types'
import { SEVERITY_COLOR } from '../lib/ui'

interface Props {
  aois: AOI[]
  incidents: Incident[]
  selectedId?: string | null
  onSelect?: (inc: Incident) => void
  height?: number
}

function bounds(aois: AOI[], incidents: Incident[]): [[number, number], [number, number]] {
  const lats: number[] = [], lons: number[] = []
  for (const a of aois) { lons.push(a.bbox[0], a.bbox[2]); lats.push(a.bbox[1], a.bbox[3]) }
  for (const i of incidents) { lons.push(i.location[0]); lats.push(i.location[1]) }
  if (!lats.length) return [[-60, -170], [75, 170]]
  return [[Math.min(...lats), Math.min(...lons)], [Math.max(...lats), Math.max(...lons)]]
}

/**
 * Leaflet map (T12). AOIs are rectangles; incidents are dots coloured by severity.
 * The dashed ring around each dot grows with total uncertainty (T68).
 */
export default function MapView({ aois, incidents, selectedId, onSelect, height = 420 }: Props) {
  return (
    <MapContainer bounds={bounds(aois, incidents)} boundsOptions={{ padding: [30, 30] }} style={{ height }} scrollWheelZoom>
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      {aois.map((a) => (
        <Rectangle key={a.id} bounds={[[a.bbox[1], a.bbox[0]], [a.bbox[3], a.bbox[2]]]}
          pathOptions={{ color: '#1c7ed6', weight: 1, fillOpacity: 0.05 }}>
          <Tooltip>{a.name}</Tooltip>
        </Rectangle>
      ))}
      {incidents.map((i) => {
        const center: [number, number] = [i.location[1], i.location[0]]
        const color = SEVERITY_COLOR[i.severity]
        return (
          <span key={i.id}>
            <Circle center={center} radius={500 + 6000 * i.uncertainty.total}
              pathOptions={{ color, weight: 1, dashArray: '4 4', fillOpacity: 0.06 }} />
            <CircleMarker center={center} radius={i.id === selectedId ? 11 : 7}
              pathOptions={{ color: '#fff', weight: 2, fillColor: color, fillOpacity: i.status === 'resolved' ? 0.35 : 0.95 }}
              eventHandlers={{ click: () => onSelect?.(i) }}>
              <Tooltip>
                {typeLabel(i.incident_type)} · {SEVERITY_LABEL[i.severity]} · {Math.round(i.confidence * 100)}% conf.
              </Tooltip>
            </CircleMarker>
          </span>
        )
      })}
    </MapContainer>
  )
}
