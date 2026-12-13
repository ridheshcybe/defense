// Mirrors docs/API_CONTRACT.md. Keep in sync with api/schemas.py.
export type Role = 'analyst' | 'responder' | 'decision_maker' | 'admin'
export type Modality = 'HS' | 'MS' | 'RGB' | 'VID' | 'TXT'
export type IncidentType =
  | 'none' | 'wildfire' | 'flood' | 'oil_spill' | 'algal_bloom' | 'industrial_plume' | 'landslide'
export type IncidentStatus = 'open' | 'acknowledged' | 'resolved' | 'dismissed'
export type Severity = 0 | 1 | 2 | 3 | 4
export type BBox = [number, number, number, number]

export interface User { id: string; username: string; name: string; role: Role; aoi_ids: string[] }
export interface LoginResponse { token: string; user: User }

export interface AOI { id: string; name: string; bbox: BBox; created_at: string }
export interface AOICreate { name: string; bbox: BBox }

export interface Uncertainty { epistemic: number; aleatoric: number; total: number }
export interface ModelRef { name: string; version: string; mock: boolean }

export interface Incident {
  id: string
  aoi_id: string
  incident_type: IncidentType
  severity: Severity
  status: IncidentStatus
  confidence: number
  uncertainty: Uncertainty
  evidence: Partial<Record<Modality, number>>
  location: [number, number]
  detected_at: string
  updated_at: string
  summary: string
  model: ModelRef
}

export interface Observation {
  modality: Modality
  captured_at: string
  uri?: string
  features?: number[]
  text?: string
}
export interface PredictRequest { aoi_id: string; observations: Observation[] }

export interface Prediction {
  aoi_id: string
  incident_type: IncidentType
  probabilities: Record<IncidentType, number>
  severity: Severity
  confidence: number
  uncertainty: Uncertainty
  evidence: Partial<Record<Modality, number>>
  model: ModelRef
  fallback: boolean
  latency_ms: number
  incident_id?: string
}

export interface DemoScenario {
  id: string; title: string; story: string; type: IncidentType | null
  request: PredictRequest
  summary: { modality: Modality; hours_ago: number }[]
}

export interface ModelInfo {
  name: string; version: string; mock: boolean
  created_at: string; metrics_file?: string; data: 'real' | 'synthetic' | 'none'
}

export type IncidentEvent =
  | { type: 'incident.created' | 'incident.updated'; data: Incident }
  | { type: 'hello'; data: { user: string } }

export const SEVERITY_LABEL: Record<Severity, string> = {
  0: 'None', 1: 'Low', 2: 'Moderate', 3: 'High', 4: 'Critical',
}
export const ROLE_LABEL: Record<Role, string> = {
  analyst: 'Analyst', responder: 'Field responder', decision_maker: 'Decision maker', admin: 'Admin',
}
export const typeLabel = (t: IncidentType) => t.replace('_', ' ')
