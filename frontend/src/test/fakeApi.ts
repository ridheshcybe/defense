import { ApiClient } from '../api/client'
import type { AOI, DemoScenario, Incident, ModelInfo, Prediction, Role, User } from '../api/types'

export const AOIS: AOI[] = [
  { id: 'aoi_1', name: 'Lake', bbox: [8.45, 45.8, 8.75, 46.1], created_at: '2026-12-01T00:00:00Z' },
  { id: 'aoi_2', name: 'River', bbox: [8.8, 45.15, 9.1, 45.45], created_at: '2026-12-01T00:00:00Z' },
]

export function incident(over: Partial<Incident> = {}): Incident {
  return {
    id: 'inc_1', aoi_id: 'aoi_1', incident_type: 'algal_bloom', severity: 2, status: 'open',
    confidence: 0.8, uncertainty: { epistemic: 0.1, aleatoric: 0.08, total: 0.13 },
    evidence: { HS: 0.6, MS: 0.4 }, location: [8.6, 45.95],
    detected_at: '2026-12-12T10:00:00Z', updated_at: '2026-12-12T10:00:00Z',
    summary: 'DEMO seed incident', model: { name: 'mock', version: '0.1.0', mock: true }, ...over,
  }
}

export const INCIDENTS: Incident[] = [
  incident(),
  incident({ id: 'inc_2', aoi_id: 'aoi_2', incident_type: 'flood', severity: 4,
    uncertainty: { epistemic: 0.4, aleatoric: 0.3, total: 0.6 }, detected_at: '2026-12-12T11:00:00Z' }),
]

export function user(role: Role): User {
  return { id: `u_${role}`, username: role, name: `Test ${role}`, role, aoi_ids: ['aoi_1'] }
}

/** ApiClient whose fetch is answered from fixtures. `role` is who logs in. */
export const MOCK_MODELS: ModelInfo[] = [{ name: 'mock', version: '0.1.0', mock: true, created_at: '', data: 'none' }]

export function prediction(over: Partial<Prediction> = {}): Prediction {
  return {
    aoi_id: 'aoi_1', incident_type: 'flood',
    probabilities: { none: 0.1, wildfire: 0.05, flood: 0.7, oil_spill: 0.05, algal_bloom: 0.04, industrial_plume: 0.03, landslide: 0.03 },
    severity: 2, confidence: 0.7, uncertainty: { epistemic: 0.1, aleatoric: 0.2, total: 0.3 },
    evidence: { MS: 1 }, model: { name: 'fusion', version: '1', mock: false }, fallback: false, latency_ms: 12, ...over,
  }
}

export function fakeClient(role: Role, opts: { models?: ModelInfo[]; predict?: Prediction; demo?: DemoScenario[] } = {}) {
  const calls: string[] = []
  const bodies: Record<string, unknown> = {}
  const fetchFn = async (url: string, init?: RequestInit) => {
    calls.push(`${init?.method ?? 'GET'} ${url}`)
    if (init?.body) bodies[url] = JSON.parse(String(init.body))
    const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status })
    if (url === '/api/auth/login') {
      const body = JSON.parse(String(init?.body))
      return body.password === 'pw' ? json({ token: 't', user: user(role) })
        : json({ error: { code: 'bad_credentials', message: 'Wrong username or password' } }, 401)
    }
    if (url === '/api/me') return json(user(role))
    if (url === '/api/aois') return json(AOIS)
    if (url.startsWith('/api/incidents')) return json(INCIDENTS)
    if (url === '/api/models') return json(opts.models ?? MOCK_MODELS)
    if (url === '/api/inference/predict') return json(opts.predict ?? prediction())
    if (url === '/api/demo/scenarios' && opts.demo) return json(opts.demo)
    if (url === '/api/demo/reset' && opts.demo) return json({ status: 'reset' })
    if (url === '/api/health') return json({ status: 'ok', version: '0.1.0', model: {} })
    return json({ error: { code: 'not_found', message: url } }, 404)
  }
  return { client: new ApiClient({ fetchFn: fetchFn as unknown as typeof fetch }), calls, bodies }
}
