import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { DemoScenario } from '../api/types'
import { AuthProvider } from '../auth/AuthContext'
import { STAGES } from '../lib/tour'
import { fakeClient, prediction } from '../test/fakeApi'
import TourView from './TourView'

const SCEN: DemoScenario[] = [{
  id: 'flood_fresh', title: 'Flood: two fresh satellite passes', story: 'Expect a flood alert.', type: 'flood',
  request: { aoi_id: 'aoi_1', observations: [{ modality: 'MS', captured_at: '2026-12-12T10:00:00Z', features: [0.1] }] },
  summary: [{ modality: 'MS', hours_ago: 20 }, { modality: 'HS', hours_ago: 72 }],
}]

async function renderTour(role: 'analyst' | 'responder', demo?: DemoScenario[], predict = prediction()) {
  const { client, calls } = fakeClient(role, { demo, predict })
  await client.login(role, 'pw')
  client.setToken('t')
  render(<AuthProvider client={client}><TourView /></AuthProvider>)
  return calls
}

describe('How it works tour (prototype)', () => {
  it('has the eight stages of Figure 1', () => {
    expect(STAGES.map((s) => s.n)).toEqual([1, 2, 3, 4, 5, 6, 7, 8])
    expect(STAGES.filter((s) => s.status === 'waiting').map((s) => s.title)).toEqual(['Encoder', 'Fusion', 'Decision'])
  })

  it('shows a stage when clicked', async () => {
    await renderTour('analyst', SCEN)
    expect(screen.getByLabelText('Stage 1: Public data')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Uncertainty/ }))
    expect(screen.getByLabelText('Stage 6: Uncertainty')).toHaveTextContent('20 times')
  })

  it('runs a scenario through the API and shows the alert', async () => {
    const calls = await renderTour('analyst', SCEN, prediction({ incident_id: 'inc_0009', confidence: 0.96,
      uncertainty: { epistemic: 0, aleatoric: 0.1, total: 0.12 } }))
    const card = (await screen.findByText('Flood: two fresh satellite passes')).closest('li')!
    expect(within(card).getByText(/multispectral \(20 h ago\), hyperspectral \(3 days ago\)/)).toBeInTheDocument()
    await userEvent.click(within(card).getByRole('button', { name: 'Run' }))
    const res = await within(card).findByLabelText('Result of Flood: two fresh satellite passes')
    expect(res).toHaveTextContent('96%')
    expect(res).toHaveTextContent('Alert raised: inc_0009')
    expect(res).toHaveTextContent('Confident')
    expect(calls).toContain('POST /api/inference/predict')
  })

  it('responders can watch but not run scenarios', async () => {
    await renderTour('responder', SCEN)
    await screen.findByText('Flood: two fresh satellite passes')
    expect(screen.queryByRole('button', { name: 'Run' })).toBeNull()
    expect(screen.getByText(/Sign in as analyst or admin/)).toBeInTheDocument()
  })

  it('explains how to start the demo when the server has none', async () => {
    await renderTour('analyst')
    await waitFor(() => expect(screen.getByText(/Demo scenarios are not enabled/)).toBeInTheDocument())
  })
})
