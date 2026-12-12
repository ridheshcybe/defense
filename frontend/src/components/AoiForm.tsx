import { useState, type FormEvent } from 'react'
import { ApiError } from '../api/client'
import type { AOI, BBox } from '../api/types'
import { useAuth } from '../auth/AuthContext'

export default function AoiForm({ onCreated }: { onCreated: (a: AOI) => void }) {
  const { client } = useAuth()
  const [name, setName] = useState('')
  const [bbox, setBbox] = useState('')
  const [error, setError] = useState<string | null>(null)

  async function submit(e: FormEvent) {
    e.preventDefault()
    const nums = bbox.split(',').map((s) => Number(s.trim()))
    if (nums.length !== 4 || nums.some(Number.isNaN)) {
      setError('Bounding box needs 4 numbers: min lon, min lat, max lon, max lat')
      return
    }
    try {
      onCreated(await client.createAoi({ name, bbox: nums as BBox }))
      setName(''); setBbox(''); setError(null)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not create area')
    }
  }

  return (
    <form onSubmit={submit} className="card" aria-label="New area of interest">
      <h3>New area of interest</h3>
      <label>Name <input value={name} onChange={(e) => setName(e.target.value)} required /></label>
      <label>Bounding box <input value={bbox} onChange={(e) => setBbox(e.target.value)}
        placeholder="8.45, 45.80, 8.75, 46.10" required /></label>
      {error && <p role="alert" className="error">{error}</p>}
      <button type="submit">Add area</button>
    </form>
  )
}
