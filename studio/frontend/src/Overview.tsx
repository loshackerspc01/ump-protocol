import { useState } from 'react'
import Graph from './Graph'
import {useEvents, useResource} from './api'
import { EventTimeline, MetricCard, PageHeader, PanelMessage, ServiceInspector, StatusIndicator } from './components'
import { demoEvents, overviewGraph } from './design'
import type { EventRecord, Graph as GraphModel, Mode } from './types'

type Summary = {counts: Record<string, number | null>; events: EventRecord[]}
const demoCards = [
  ['Active services', '12', '10 healthy · 2 pending'], ['Workflows', '03', '2 running · 1 waiting'],
  ['Factory requests', '01', 'Awaiting approval'], ['Artifacts', '148', 'Persisted results'],
]
const liveCards = [
  ['Registered services', 'services', 'Registry bindings'], ['Workflows', 'workflows', 'Active for this owner'],
  ['Factory requests', 'factory', 'Open for this owner'], ['Artifacts', 'artifacts', 'Available to this owner'],
]

export default function Overview({mode, topologyOnly = false}: {mode: Mode; topologyOnly?: boolean}) {
  const demo = mode === 'demo'
  const [selected, select] = useState('runtime')
  const events = useEvents(!demo)
  const last = events.records[0]?.sequence ?? 0
  const summary = useResource<Summary>(demo || topologyOnly ? null : '/overview', last)
  const topology = useResource<GraphModel>(demo ? null : '/topology')
  const current = demo ? overviewGraph : topology.data
  const service = current?.nodes.find(node => node.id === selected)
  return <>
    <PageHeader title={topologyOnly ? 'System topology' : 'System overview'}
      subtitle={topologyOnly ? 'Inspect the relationships between configured services.' : 'Monitor the UMP ecosystem and its containerized capabilities.'}
      action={demo ? <StatusIndicator tone="pending" className="mode-badge">DEMO DATA</StatusIndicator> :
        <StatusIndicator tone="info" className="mode-badge">OPERATIONAL</StatusIndicator>}/>
    {!topologyOnly && <>
      <PanelMessage error={summary.error}/>
      <section className="metric-grid" aria-label="System metrics">
        {(demo ? demoCards : liveCards).map(([label, value, detail]) =>
          <MetricCard key={label} label={label}
            value={demo ? value : summary.data?.counts[value] ?? '—'}
            detail={!demo && summary.data?.counts[value] == null ? 'Unavailable' : detail}/>)}
      </section>
    </>}
    <div className="workspace">
      <section className="panel graph-panel"><h2>System topology</h2>
        <p className="muted">{demo ? 'Declared connections · illustrative environment' : 'Declared connections · current service health'}</p>
        {current ? <Graph model={current} onSelect={select} exact={demo}/> :
          <PanelMessage error={topology.error} pending={topology.pending}/>}
      </section>
      <ServiceInspector title={service?.title ?? 'Service details'} className="overview-inspector"
        status={demo && service ? 'Healthy' : service?.status}
        tone={service?.status === 'Unavailable' ? 'error' : 'healthy'}
        items={demo && selected === 'runtime' ? [
          ['Service identity', 'ump-runtime / v0.6'], ['Execution model', 'Persistent DAG orchestration'],
          ['Transport', 'NATS JetStream'], ['Authorization', 'Independent Policy Engine'],
        ] : service ? [
          ['Service identity', service.id], ['Role', service.caption], ['Instance', service.instance_id ?? 'Demo'],
        ] : []}>
        <a className="text-action" href={'/' + mode + '/services'}>View service details&nbsp; →</a>
      </ServiceInspector>
    </div>
    {!topologyOnly && <EventTimeline records={demo ? demoEvents : events.records.slice(0, 8)}
      state={demo ? undefined : events.connection}/>}
  </>
}
