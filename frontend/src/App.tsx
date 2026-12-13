import { useState } from 'react'
import { ROLE_LABEL, type Role } from './api/types'
import { AuthProvider, can, useAuth } from './auth/AuthContext'
import Login from './pages/Login'
import Onboarding, { needsOnboarding } from './components/Onboarding'
import { ModelStatusBadge } from './components/ModelStatus'
import AnalystView from './views/AnalystView'
import ResponderView from './views/ResponderView'
import DecisionView from './views/DecisionView'
import AdminView from './views/AdminView'
import TourView from './views/TourView'

const VIEWS: Record<Role, () => React.JSX.Element> = {
  analyst: AnalystView,
  responder: ResponderView,
  decision_maker: DecisionView,
  admin: AdminView,
}

export function Shell() {
  const { user, loading } = useAuth()
  if (loading) return <p className="center muted">Loading…</p>
  if (!user) return <Login />
  // keyed by user: the next person to sign in starts in their own view, not the last one's tour or "View as"
  return <SignedIn key={user.id} />
}

function SignedIn() {
  const { user: maybeUser, logout } = useAuth()
  const user = maybeUser!
  const [viewAs, setViewAs] = useState<Role | null>(null)
  const [helpOpen, setHelpOpen] = useState(false)
  const [tour, setTour] = useState(false)
  const [, rerender] = useState(0)
  const role = viewAs && can.switchView(user.role) ? viewAs : user.role
  const View = VIEWS[role]
  return (
    <div className="app">
      <header className="topbar">
        <strong>SentinelFusion</strong>
        <span className="muted">{ROLE_LABEL[role]} view</span>
        <ModelStatusBadge />
        <span className="spacer" />
        {can.switchView(user.role) && (
          <label className="small">
            View as{' '}
            <select value={role} onChange={(e) => setViewAs(e.target.value as Role)} aria-label="View as role">
              {(Object.keys(VIEWS) as Role[]).map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
            </select>
          </label>
        )}
        <button className={tour ? '' : 'link'} onClick={() => setTour((v) => !v)} aria-pressed={tour}>
          {tour ? 'Back to my view' : 'How it works'}
        </button>
        <button className="link" onClick={() => setHelpOpen(true)}>Help</button>
        <span>{user.name}</span>
        <button onClick={logout}>Sign out</button>
      </header>
      {tour ? <TourView /> : <View />}
      {(helpOpen || needsOnboarding(user.id)) && (
        <Onboarding userId={user.id} role={role} onDone={() => { setHelpOpen(false); rerender((n) => n + 1) }} />
      )}
    </div>
  )
}

export default function App() {
  return (
    <AuthProvider>
      <Shell />
    </AuthProvider>
  )
}
