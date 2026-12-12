import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { upsert } from '../data/useIncidents'
import { briefLines, exportBrief } from '../lib/pdf'
import { AOIS, INCIDENTS, incident } from '../test/fakeApi'
import Onboarding, { needsOnboarding } from './Onboarding'
import { uncertaintyLevel } from '../lib/ui'
import { ConfidencePanel } from './Uncertainty'

describe('uncertainty UI (T68)', () => {
  it('maps total uncertainty to plain language', () => {
    expect(uncertaintyLevel(0.1).label).toBe('Confident')
    expect(uncertaintyLevel(0.3).label).toBe('Some uncertainty')
    expect(uncertaintyLevel(0.7).label).toBe('Highly uncertain')
  })

  it('renders confidence, uncertainty split, evidence and mock badge', () => {
    render(<ConfidencePanel item={INCIDENTS[1]} />)
    expect(screen.getByRole('meter', { name: 'Confidence' })).toHaveAttribute('aria-valuenow', '80')
    expect(screen.getByRole('meter', { name: 'Total uncertainty' })).toHaveAttribute('aria-valuenow', '60')
    expect(screen.getByRole('meter', { name: /epistemic/ })).toHaveAttribute('aria-valuenow', '40')
    expect(screen.getByRole('meter', { name: 'Hyperspectral' })).toBeInTheDocument()
    expect(screen.getByText('MOCK model')).toBeInTheDocument()
    expect(screen.getByText('Highly uncertain.')).toBeInTheDocument()
  })
})

describe('PDF brief (T15)', () => {
  const input = { aois: AOIS, incidents: INCIDENTS, generatedAt: new Date('2026-12-12T12:00:00Z') }
  it('orders by severity and warns about mock results', () => {
    const lines = briefLines(input)
    expect(lines.some((l) => l.includes('MOCK model'))).toBe(true)
    const first = lines.findIndex((l) => l.startsWith('1. '))
    expect(lines[first]).toContain('CRITICAL: flood in River')
  })
  it('no mock warning when all models are real', () => {
    const real = INCIDENTS.map((i) => ({ ...i, model: { ...i.model, mock: false } }))
    expect(briefLines({ ...input, incidents: real }).some((l) => l.includes('MOCK'))).toBe(false)
  })
  it('builds a PDF document', () => {
    expect(exportBrief(input).getNumberOfPages()).toBeGreaterThanOrEqual(1)
  })
})

describe('live updates (T70)', () => {
  it('upsert replaces existing and inserts new incidents newest first', () => {
    const updated = upsert(INCIDENTS, { ...INCIDENTS[0], status: 'resolved' })
    expect(updated.find((i) => i.id === 'inc_1')?.status).toBe('resolved')
    const added = upsert(INCIDENTS, incident({ id: 'inc_9', detected_at: '2026-12-12T23:00:00Z' }))
    expect(added[0].id).toBe('inc_9')
    expect(added).toHaveLength(3)
  })
})

describe('onboarding (T14)', () => {
  beforeEach(() => localStorage.clear())
  it('walks through 4 steps and remembers completion', async () => {
    const done = vi.fn()
    render(<Onboarding userId="u1" role="responder" onDone={done} />)
    expect(needsOnboarding('u1')).toBe(true)
    for (let i = 0; i < 3; i++) await userEvent.click(screen.getByRole('button', { name: 'Next' }))
    expect(screen.getByText('Step 4 of 4')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Get started' }))
    expect(done).toHaveBeenCalled()
    expect(needsOnboarding('u1')).toBe(false)
  })
})
