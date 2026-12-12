import { useCallback, useEffect, useState } from 'react'
import type { AOI, Incident, IncidentEvent } from '../api/types'
import { useAuth } from '../auth/AuthContext'

export function upsert(list: Incident[], inc: Incident): Incident[] {
  const i = list.findIndex((x) => x.id === inc.id)
  const next = i === -1 ? [inc, ...list] : list.map((x) => (x.id === inc.id ? inc : x))
  return next.sort((a, b) => b.detected_at.localeCompare(a.detected_at))
}

/** Loads AOIs + incidents and keeps them live over the WebSocket (T70). */
export function useIncidents() {
  const { client } = useAuth()
  const [aois, setAois] = useState<AOI[]>([])
  const [incidents, setIncidents] = useState<Incident[]>([])
  const [error, setError] = useState<string | null>(null)
  const [live, setLive] = useState(false)

  const refresh = useCallback(async () => {
    try {
      const [a, i] = await Promise.all([client.aois(), client.incidents()])
      setAois(a)
      setIncidents(i)
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load')
    }
  }, [client])

  useEffect(() => { void refresh() }, [refresh])

  useEffect(() => {
    if (typeof WebSocket === 'undefined' || !client.token) return
    let ws: WebSocket | null = null
    let stopped = false
    let retry: ReturnType<typeof setTimeout> | undefined
    let delay = 1000
    const connect = () => {
      ws = new WebSocket(client.wsUrl())
      ws.onopen = () => { setLive(true); delay = 1000 }
      ws.onmessage = (m) => {
        const ev = JSON.parse(m.data) as IncidentEvent
        if (ev.type === 'incident.created' || ev.type === 'incident.updated') {
          setIncidents((list) => upsert(list, ev.data))
        }
      }
      ws.onclose = () => {
        setLive(false)
        if (!stopped) { retry = setTimeout(connect, delay); delay = Math.min(delay * 2, 30000) }
      }
    }
    connect()
    return () => { stopped = true; clearTimeout(retry); ws?.close() }
  }, [client])

  const replace = useCallback((inc: Incident) => setIncidents((l) => upsert(l, inc)), [])
  return { aois, incidents, error, live, refresh, replace, setAois }
}
