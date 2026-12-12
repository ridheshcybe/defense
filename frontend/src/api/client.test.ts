import { ApiClient, ApiError } from './client'

function fakeFetch(status: number, body: unknown) {
  return vi.fn(async () => new Response(JSON.stringify(body), { status }))
}

describe('ApiClient', () => {
  it('sends bearer token and parses JSON', async () => {
    const f = fakeFetch(200, [{ id: 'aoi_1' }])
    const c = new ApiClient({ token: 'tok', fetchFn: f as unknown as typeof fetch })
    expect(await c.aois()).toEqual([{ id: 'aoi_1' }])
    const [url, init] = f.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe('/api/aois')
    expect((init.headers as Record<string, string>).Authorization).toBe('Bearer tok')
  })

  it('builds incident query strings without empty values', async () => {
    const f = fakeFetch(200, [])
    const c = new ApiClient({ fetchFn: f as unknown as typeof fetch })
    await c.incidents({ aoi_id: 'a', min_severity: 2, status: undefined })
    expect((f.mock.calls[0] as unknown as [string])[0]).toBe('/api/incidents?aoi_id=a&min_severity=2')
  })

  it('maps the error envelope to ApiError', async () => {
    const c = new ApiClient({ fetchFn: fakeFetch(403, { error: { code: 'forbidden', message: 'no' } }) as unknown as typeof fetch })
    await expect(c.me()).rejects.toMatchObject({ status: 403, code: 'forbidden', message: 'no' })
  })

  it('reports network failures', async () => {
    const c = new ApiClient({ fetchFn: (async () => { throw new TypeError('down') }) as unknown as typeof fetch })
    const err = await c.me().catch((e) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect(err.code).toBe('network_error')
  })
})
