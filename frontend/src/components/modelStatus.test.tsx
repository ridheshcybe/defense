import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ModelInfo } from '../api/types'
import { AuthProvider } from '../auth/AuthContext'
import { modelStatus, predictionNotes } from '../lib/model'
import { AOIS, fakeClient, prediction } from '../test/fakeApi'
import { ModelStatusBadge, PredictionModelNote } from './ModelStatus'
import PredictForm from './PredictForm'
import { MockBadge } from './Uncertainty'

const REAL: ModelInfo = { name: 'fusion', version: '3', mock: false, created_at: '2026-12-20T00:00:00Z', data: 'real' }

describe('model status (T66)', () => {
  it('describes mock, synthetic, real and unknown models', () => {
    expect(modelStatus(null).tone).toBe('warn')
    expect(modelStatus({ ...REAL, mock: true, data: 'none' }).label).toBe('Placeholder model')
    expect(modelStatus({ ...REAL, data: 'synthetic' })).toMatchObject({ tone: 'bad', label: 'fusion v3 · synthetic data' })
    expect(modelStatus(REAL)).toMatchObject({ tone: 'ok', label: 'fusion v3' })
  })

  it('adds caveats to predictions', () => {
    expect(predictionNotes(prediction({ fallback: true, model: { name: 'm', version: '0', mock: true } }))[0])
      .toMatch(/could not use these observations/)
    expect(predictionNotes(prediction())[0]).toMatch(/Severity is a rule/)
    expect(predictionNotes(prediction({ incident_type: 'none' }))).toEqual([])
    expect(predictionNotes(prediction({ model: { name: 'm', version: '0', mock: true } }))[0]).toMatch(/placeholder/)
  })

  it.each([
    [undefined, 'Model: Placeholder model'],
    [[REAL], 'Model: fusion v3'],
    [[{ ...REAL, data: 'synthetic' as const }], 'Model: fusion v3 · synthetic data'],
  ])('top-bar badge %#', async (models, text) => {
    const { client } = fakeClient('analyst', { models })
    render(<AuthProvider client={client}><ModelStatusBadge /></AuthProvider>)
    expect(await screen.findByText(text)).toBeInTheDocument()
  })

  it('real incidents show model name and version instead of MOCK', () => {
    render(<MockBadge model={{ name: 'fusion', version: '3', mock: false }} />)
    expect(screen.getByText('fusion v3')).toBeInTheDocument()
  })

  it('prediction note flags a fallback', () => {
    render(<PredictionModelNote p={prediction({ fallback: true, model: { name: 'mock', version: '0.1.0', mock: true } })} />)
    expect(screen.getByText('fallback')).toBeInTheDocument()
    expect(screen.getByText(/could not use these observations/)).toBeInTheDocument()
  })

  it('predict form sends the tile path as uri for HS/MS only and shows who answered', async () => {
    const { client, bodies } = fakeClient('analyst')
    render(<AuthProvider client={client}><PredictForm aois={AOIS} /></AuthProvider>)
    await userEvent.click(screen.getByLabelText('TXT'))
    await userEvent.type(screen.getByLabelText(/Tile path/), 'ds/tiles/t1.npz')
    await userEvent.click(screen.getByRole('button', { name: 'Predict' }))
    await waitFor(() => expect(screen.getByLabelText('Model used')).toBeInTheDocument())
    const obs = (bodies['/api/inference/predict'] as { observations: { modality: string; uri?: string }[] }).observations
    expect(obs.find((o) => o.modality === 'MS')?.uri).toBe('ds/tiles/t1.npz')
    expect(obs.find((o) => o.modality === 'TXT')?.uri).toBeUndefined()
    expect(screen.getByText('fusion v1', { selector: 'strong' })).toBeInTheDocument()
  })
})
