import { useEffect, useState } from 'react'
import type { ModelInfo } from '../api/types'
import { useAuth } from '../auth/AuthContext'

/** The model the API currently serves (first entry of GET /api/models). */
export function useModelStatus(): { model: ModelInfo | null; loaded: boolean } {
  const { client } = useAuth()
  const [model, setModel] = useState<ModelInfo | null>(null)
  const [loaded, setLoaded] = useState(false)
  useEffect(() => {
    let alive = true
    client.models()
      .then((ms) => { if (alive) setModel(ms[0] ?? null) })
      .catch(() => { if (alive) setModel(null) })
      .finally(() => { if (alive) setLoaded(true) })
    return () => { alive = false }
  }, [client])
  return { model, loaded }
}
