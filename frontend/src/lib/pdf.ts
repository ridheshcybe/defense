import { jsPDF } from 'jspdf'
import type { AOI, Incident } from '../api/types'
import { SEVERITY_LABEL, typeLabel } from '../api/types'
import { uncertaintyLevel } from './ui'

export interface BriefInput { aois: AOI[]; incidents: Incident[]; generatedAt: Date }

/** Plain-text lines of the decision brief (separate so it can be unit-tested). */
export function briefLines({ aois, incidents, generatedAt }: BriefInput): string[] {
  const name = (id: string) => aois.find((a) => a.id === id)?.name ?? id
  const sorted = [...incidents].sort((a, b) => b.severity - a.severity)
  const anyMock = incidents.some((i) => i.model.mock)
  const lines = [
    'SentinelFusion decision brief',
    `Generated ${generatedAt.toISOString().replace('T', ' ').slice(0, 16)} UTC`,
    `${incidents.length} active incident(s) across ${new Set(incidents.map((i) => i.aoi_id)).size} area(s).`,
  ]
  if (anyMock) lines.push('WARNING: some results come from the MOCK model, not a trained model. Do not act on them alone.')
  lines.push('')
  sorted.forEach((i, n) => {
    const lvl = uncertaintyLevel(i.uncertainty.total)
    lines.push(
      `${n + 1}. ${SEVERITY_LABEL[i.severity].toUpperCase()}: ${typeLabel(i.incident_type)} in ${name(i.aoi_id)} (${i.status})`,
      `   Confidence ${Math.round(i.confidence * 100)}%, ${lvl.label.toLowerCase()} (uncertainty ${Math.round(i.uncertainty.total * 100)}%). ${lvl.advice}`,
      `   Location ${i.location[1].toFixed(4)}, ${i.location[0].toFixed(4)}; detected ${i.detected_at.slice(0, 16).replace('T', ' ')} UTC.`,
      `   ${i.summary}`,
    )
  })
  return lines
}

export function exportBrief(input: BriefInput, filename = 'sentinelfusion-brief.pdf'): jsPDF {
  const doc = new jsPDF({ unit: 'pt', format: 'a4' })
  const margin = 48
  const width = doc.internal.pageSize.getWidth() - margin * 2
  const bottom = doc.internal.pageSize.getHeight() - margin
  let y = margin
  briefLines(input).forEach((line, idx) => {
    doc.setFont('helvetica', idx === 0 ? 'bold' : 'normal')
    doc.setFontSize(idx === 0 ? 16 : 10)
    for (const part of doc.splitTextToSize(line || ' ', width) as string[]) {
      if (y > bottom) { doc.addPage(); y = margin }
      doc.text(part, margin, y)
      y += idx === 0 ? 22 : 14
    }
  })
  if (typeof window !== 'undefined' && !import.meta.env.VITEST) doc.save(filename)
  return doc
}
