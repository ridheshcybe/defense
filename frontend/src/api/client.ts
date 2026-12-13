import type {
  AOI, AOICreate, DemoScenario, Incident, IncidentStatus, LoginResponse, ModelInfo, Prediction, PredictRequest, User,
} from './types'

export class ApiError extends Error {
  status: number
  code: string
  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

type Fetch = typeof fetch

export class ApiClient {
  token: string | null
  private base: string
  private fetchFn: Fetch

  constructor(opts: { base?: string; token?: string | null; fetchFn?: Fetch } = {}) {
    this.base = opts.base ?? ''
    this.token = opts.token ?? null
    this.fetchFn = opts.fetchFn ?? ((...a) => fetch(...a))
  }

  private async req<T>(method: string, path: string, body?: unknown): Promise<T> {
    const headers: Record<string, string> = {}
    if (body !== undefined) headers['Content-Type'] = 'application/json'
    if (this.token) headers.Authorization = `Bearer ${this.token}`
    let res: Response
    try {
      res = await this.fetchFn(this.base + path, {
        method, headers, body: body === undefined ? undefined : JSON.stringify(body),
      })
    } catch {
      throw new ApiError(0, 'network_error', 'Cannot reach the SentinelFusion server')
    }
    const data = res.status === 204 ? null : await res.json().catch(() => null)
    if (!res.ok) {
      const err = data?.error ?? {}
      throw new ApiError(res.status, err.code ?? 'http_error', err.message ?? res.statusText)
    }
    return data as T
  }

  login(username: string, password: string) {
    return this.req<LoginResponse>('POST', '/api/auth/login', { username, password })
  }
  me() { return this.req<User>('GET', '/api/me') }
  aois() { return this.req<AOI[]>('GET', '/api/aois') }
  createAoi(body: AOICreate) { return this.req<AOI>('POST', '/api/aois', body) }
  incidents(q: { aoi_id?: string; status?: IncidentStatus; min_severity?: number } = {}) {
    const p = new URLSearchParams()
    for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== '') p.set(k, String(v))
    const qs = p.toString()
    return this.req<Incident[]>('GET', `/api/incidents${qs ? `?${qs}` : ''}`)
  }
  setStatus(id: string, status: IncidentStatus) {
    return this.req<Incident>('PATCH', `/api/incidents/${id}`, { status })
  }
  predict(body: PredictRequest) { return this.req<Prediction>('POST', '/api/inference/predict', body) }
  models() { return this.req<ModelInfo[]>('GET', '/api/models') }
  health() { return this.req<{ status: string; version: string; model: ModelInfo }>('GET', '/api/health') }

  demoScenarios() { return this.req<DemoScenario[]>('GET', '/api/demo/scenarios') }
  demoReset() { return this.req<{ status: string }>('POST', '/api/demo/reset') }

  setToken(token: string | null) { this.token = token }

  wsUrl(): string {
    const loc = typeof window !== 'undefined' ? window.location : { protocol: 'http:', host: 'localhost' }
    const proto = loc.protocol === 'https:' ? 'wss:' : 'ws:'
    const host = this.base ? new URL(this.base).host : loc.host
    return `${proto}//${host}/ws/incidents?token=${encodeURIComponent(this.token ?? '')}`
  }
}
