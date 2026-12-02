import type { ReactNode } from 'react'
import { navigation } from './design'
import type { EventRecord, Mode, StatusTone } from './types'

export function NavigationItem({href, label, selected}: {href: string; label: string; selected: boolean}) {
  return <a className="nav-item" href={href} aria-current={selected ? 'page' : undefined}>{label}</a>
}

export function Sidebar({mode, section, federation, infrastructure}: {mode: Mode; section: string; federation?: boolean; infrastructure?: boolean}) {
  const baseLinks = federation ? [...navigation.slice(0, 3), ['federation', 'Federation'] as const, ...navigation.slice(3)] : navigation
  const links = infrastructure ? [...baseLinks, ['infrastructure', 'Infrastructure'] as const] : baseLinks
  return <aside className="sidebar">
    <a className="brand" href={'/' + mode}>UMP / STUDIO</a>
    <span className="eyebrow">CONTROL PLANE&nbsp; / &nbsp;{federation ? '0.7' : '0.6'}</span>
    <span className="eyebrow workspace-label">WORKSPACE</span>
    <nav aria-label="Studio workspace">{links.map(([id, label]) =>
      <NavigationItem key={id} href={'/' + mode + (id === 'overview' ? '' : '/' + id)}
        label={label} selected={section === id}/>)}</nav>
    <div className="environment"><span className="eyebrow">LOCAL ENVIRONMENT</span>
      <a href={'/' + (mode === 'demo' ? 'operate' : 'demo')}
        aria-label={mode === 'demo' ? 'Open operational workspace' : 'Open demo workspace'}>
        {mode === 'demo' ? 'Demo workspace' : 'Operational workspace'}
      </a>
    </div>
  </aside>
}

export function StatusIndicator({children, tone = 'healthy', className = ''}: {
  children: ReactNode; tone?: StatusTone; className?: string
}) {
  return <span className={'status tone-' + tone + ' ' + className}>{children}</span>
}

export function MetricCard({label, value, detail}: {label: string; value: ReactNode; detail: ReactNode}) {
  return <article className="metric"><p>{label}</p><strong>{value}</strong><small>{detail}</small></article>
}

export function PageHeader({title, subtitle, action}: {title: string; subtitle?: string; action?: ReactNode}) {
  return <header className="page-header"><div><h1>{title}</h1>{subtitle && <p>{subtitle}</p>}</div>{action}</header>
}

export function EventTimeline({records, title = 'Recent events', state, details = false}: {
  records: EventRecord[]; title?: string; state?: string; details?: boolean
}) {
  return <section className="panel timeline" aria-label={title}>
    <div className="heading-row"><h2>{title}</h2>{state && <span className="muted">{state}</span>}</div>
    {records.length ? <ul>{records.map(event => <li key={event.message_id}>
      <time dateTime={event.at}>{event.at.includes('T') ? new Date(event.at).toLocaleTimeString('en-GB') : event.at}</time>
      <span className="event-name">{event.type}</span><span>{event.task_id || event.source}</span>
      {details && event.correlation_id && <code title={event.correlation_id}>{event.correlation_id}</code>}
    </li>)}</ul> : <p className="muted">No authorized events yet.</p>}
  </section>
}

export function Details({items}: {items: [string, ReactNode][]}) {
  return <dl className="details">{items.map(([label, value]) =>
    <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
}

export function ServiceInspector({title, status, tone, items, children, className = ''}: {
  title: string; status?: string; tone?: StatusTone; items: [string, ReactNode][]; children?: ReactNode; className?: string
}) {
  return <section className={'panel inspector ' + className} aria-label={title}>
    <h2>{title}</h2>{status && <StatusIndicator tone={tone}>{status}</StatusIndicator>}
    <Details items={items}/>{children}
  </section>
}

export function ResourceMonitor({metrics}: {metrics?: {active_workflows?: number; mean_workflow_seconds?: number; tasks?: unknown}}) {
  return <section className="panel resource-monitor"><h2>Runtime metrics</h2>
    {metrics ? <Details items={[
      ['Active workflows', metrics.active_workflows ?? 'Unavailable'],
      ['Mean workflow time', typeof metrics.mean_workflow_seconds === 'number' && metrics.mean_workflow_seconds > 0
        ? metrics.mean_workflow_seconds.toFixed(3) + ' s' : 'No measured durations'],
      ['CPU and memory', 'Unavailable from Runtime'],
    ]}/> : <p className="muted">Runtime metrics are unavailable.</p>}
  </section>
}

export function FactoryStage({index, label, state}: {index: number; label: string; state: string}) {
  return <li className="factory-stage">
    <span className="stage-index" aria-hidden="true">{String(index + 1).padStart(2, '0')}</span>
    <span>{label}</span><span className={'stage-state ' + (state === 'Failed' ? 'error-text' : '')}>{state}</span>
  </li>
}

export function PanelMessage({error, pending, empty}: {error?: string; pending?: boolean; empty?: string}) {
  if (error) return <p className="error-text" role="alert">{error}</p>
  if (pending) return <p className="muted" role="status">Loading…</p>
  return empty ? <p className="muted">{empty}</p> : null
}

export function ActionButton({children, tone = 'healthy', onClick, disabled, className = ''}: {
  children: ReactNode; tone?: StatusTone; onClick?: () => void; disabled?: boolean; className?: string
}) {
  return <button type="button" className={'action tone-' + tone + ' ' + className} onClick={onClick}
    disabled={disabled}>{children}</button>
}
