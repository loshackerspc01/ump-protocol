import {lazy, StrictMode, Suspense, useEffect, useState} from 'react'
import {createRoot} from 'react-dom/client'
import '@fontsource-variable/inter'
import './tokens.css'
import './studio.css'
import {getSession, readable, request, StudioError} from './api'
import {PageHeader, PanelMessage, Sidebar} from './components'
import {navigation} from './design'
import type {Mode, Session} from './types'

const Overview = lazy(() => import('./Overview'))
const Builder = lazy(() => import('./Builder'))
const Factory = lazy(() => import('./Factory'))
const Federation = lazy(() => import('./Federation'))
const Infrastructure = lazy(() => import('./Infrastructure'))
const workspace = () => import('./Workspace')
const Services = lazy(() => workspace().then(value => ({default: value.Services})))
const Artifacts = lazy(() => workspace().then(value => ({default: value.Artifacts})))
const Cognitive = lazy(() => workspace().then(value => ({default: value.Cognitive})))
const Memory = lazy(() => workspace().then(value => ({default: value.Memory})))
const Adaptive = lazy(() => workspace().then(value => ({default: value.Adaptive})))
const Observability = lazy(() => workspace().then(value => ({default: value.Observability})))
const Settings = lazy(() => workspace().then(value => ({default: value.Settings})))

function Login({error, onLogin}: {error: string; onLogin: (value: Session) => void}) {
  const [token, setToken] = useState('')
  const [failure, setFailure] = useState('')
  const [busy, setBusy] = useState(false)
  return <>
    <PageHeader title="Operational workspace" subtitle="Sign in with a scoped UMP Studio credential."/>
    <section className="panel login"><form className="stack" onSubmit={event => {
      event.preventDefault(); setBusy(true); setFailure('')
      request('/session', {method: 'POST', body: {token}}).then(getSession).then(onLogin)
        .catch(error => setFailure(readable(error))).finally(() => {setBusy(false); setToken('')})
    }}>
      <label>Studio credential<input type="password" autoComplete="off" required value={token} onChange={e => setToken(e.target.value)}/></label>
      <button className="action tone-info" disabled={busy}>Sign in</button>
      <PanelMessage error={failure || error}/>
      <a className="text-action" href="/demo">Open demo workspace →</a>
    </form></section>
  </>
}

function Surface({section, mode, session, logout}: {section: string; mode: Mode; session?: Session; logout: () => void}) {
  if (section === 'overview' || section === 'topology') return <Overview mode={mode} topologyOnly={section === 'topology'}/>
  if (section === 'workflows') return <Builder mode={mode} session={session}/>
  if (['factory', 'deployments', 'approvals'].includes(section)) return <Factory mode={mode} session={session} view={section}/>
  if (!session) return <>
    <PageHeader title={navigation.find(item => item[0] === section)?.[1] ?? 'Workspace'}/>
    <section className="panel"><p className="muted">Open the operational workspace to access this view.</p>
      <a className="text-action" href={'/operate/' + section}>Open operational workspace →</a></section>
  </>
  switch (section) {
    case 'infrastructure': return session.features.infrastructure
      ? <Infrastructure/> : <PanelMessage error="Infrastructure reader access required."/>
    case 'federation': return session.features.federation ? <Federation/> : <PanelMessage error="Federation is not configured."/>
    case 'services': return <Services/>
    case 'artifacts': return <Artifacts/>
    case 'ai': return <Cognitive session={session}/>
    case 'memory': return <Memory session={session}/>
    case 'adaptive': return <Adaptive session={session}/>
    case 'observability': return <Observability/>
    case 'security': return <Observability security/>
    case 'settings': return <Settings session={session} onLogout={logout}/>
    default: return <Overview mode={mode}/>
  }
}

function App() {
  const [, workspace, segment] = location.pathname.split('/')
  const mode: Mode = workspace === 'operate' ? 'operate' : 'demo'
  const section = navigation.some(row => row[0] === segment) || (mode === 'operate' && ['federation', 'infrastructure'].includes(segment)) ? segment : 'overview'
  const [session, setSession] = useState<Session>()
  const [loading, setLoading] = useState(mode === 'operate')
  const [error, setError] = useState('')
  useEffect(() => {
    if (mode !== 'operate') return
    let active = true
    getSession().then(value => {if (active) setSession(value)}).catch(error => {
      if (active && !(error instanceof StudioError && error.status === 401)) setError(readable(error))
    }).finally(() => {if (active) setLoading(false)})
    return () => {active = false}
  }, [mode])
  return <div className="app-shell" data-mode={mode}>
    <a href="#main" className="skip-link">Skip to workspace</a>
    <Sidebar mode={mode} section={section} federation={session?.features.federation} infrastructure={session?.features.infrastructure}/>
    <main id="main" tabIndex={-1}>
      {mode === 'operate' && !session ?
        loading ? <PanelMessage pending/> : <Login error={error} onLogin={setSession}/> :
        <Suspense fallback={<PanelMessage pending/>}><Surface mode={mode} section={section} session={session}
          logout={() => setSession(undefined)}/></Suspense>}
    </main>
  </div>
}

createRoot(document.getElementById('root')!).render(<StrictMode><App/></StrictMode>)
