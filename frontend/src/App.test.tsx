import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { Role } from './api/types'
import { AuthProvider } from './auth/AuthContext'
import { fakeClient } from './test/fakeApi'

vi.mock('./components/MapView', async (orig) => ({
  ...(await orig<typeof import('./components/MapView')>()),
  default: () => <div data-testid="map" />,
}))

// App wraps its own provider; render the Shell by mounting App with an injected client.
async function loginAs(role: Role, password = 'pw') {
  const { client } = fakeClient(role)
  localStorage.setItem(`sf.onboarded.u_${role}`, '1')
  const { Shell } = await import('./App')
  render(<AuthProvider client={client}><Shell /></AuthProvider>)
  await userEvent.type(screen.getByLabelText('Username'), role)
  await userEvent.type(screen.getByLabelText('Password'), password)
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
}

beforeEach(() => { sessionStorage.clear(); localStorage.clear() })

describe('App', () => {
  it('shows the login form first', async () => {
    const { Shell } = await import('./App')
    render(<AuthProvider client={fakeClient('analyst').client}><Shell /></AuthProvider>)
    expect(screen.getByRole('form', { name: 'Sign in' })).toBeInTheDocument()
  })

  it('shows an error on bad credentials', async () => {
    await loginAs('analyst', 'nope')
    expect(await screen.findByRole('alert')).toHaveTextContent('Wrong username or password')
  })

  it('opens the system tour, and the next sign-in starts in its own view', async () => {
    await loginAs('analyst')
    await userEvent.click(await screen.findByRole('button', { name: 'How it works' }))
    expect(screen.getByRole('heading', { name: 'How SentinelFusion works' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Sign out' }))
    await userEvent.type(await screen.findByLabelText('Username'), 'analyst')
    await userEvent.type(screen.getByLabelText('Password'), 'pw')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByText('Analyst view')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'How SentinelFusion works' })).toBeNull()
  })

  it('analyst sees map, incidents and the inference tool', async () => {
    await loginAs('analyst')
    expect(await screen.findByText('Analyst view')).toBeInTheDocument()
    expect(screen.getByTestId('map')).toBeInTheDocument()
    expect(screen.getByRole('form', { name: 'Run inference' })).toBeInTheDocument()
    await waitFor(() => expect(screen.getAllByText('flood').length).toBeGreaterThan(0))
  })

  it('responder has no inference tool and sees the top priority card', async () => {
    await loginAs('responder')
    expect(await screen.findByText('Highest priority')).toBeInTheDocument()
    expect(screen.queryByRole('form', { name: 'Run inference' })).not.toBeInTheDocument()
  })

  it('decision maker sees summary and PDF export, no status buttons', async () => {
    await loginAs('decision_maker')
    expect(await screen.findByRole('button', { name: 'Export PDF brief' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Acknowledge' })).not.toBeInTheDocument()
  })

  it('every role view shows which model is answering', async () => {
    for (const role of ['analyst', 'responder', 'decision_maker', 'admin'] as Role[]) {
      const { unmount } = render(<></>)
      unmount()
      sessionStorage.clear()
      document.body.innerHTML = ''
      await loginAs(role)
      expect(await screen.findByText('Model: Placeholder model')).toBeInTheDocument()
    }
  })

  it('admin can switch views', async () => {
    await loginAs('admin')
    const sel = await screen.findByLabelText('View as role')
    await userEvent.selectOptions(sel, 'decision_maker')
    expect(screen.getByText('Decision maker view')).toBeInTheDocument()
  })

  it('shows onboarding on first login', async () => {
    const { client } = fakeClient('analyst')
    const { Shell } = await import('./App')
    render(<AuthProvider client={client}><Shell /></AuthProvider>)
    await userEvent.type(screen.getByLabelText('Username'), 'a')
    await userEvent.type(screen.getByLabelText('Password'), 'pw')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('dialog')).toHaveTextContent('Welcome, Analyst')
  })
})
