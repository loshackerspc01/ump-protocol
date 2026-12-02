import {useEffect, useState} from 'react'
import {useEvents, useResource} from './api'
import {Details, EventTimeline, MetricCard, PageHeader, PanelMessage, ServiceInspector, StatusIndicator} from './components'
import Graph from './Graph'
import type {Graph as Model, StatusTone} from './types'

type Peer = {id: string; state: string; region: string; trust_domain: string; last_seen: string | null; latency_ms: number | null}
type Capability = {reference: string; instance_id: string; capability_id: string; service_version: string; classification: string}
export type FederationSnapshot = {
  instance: {instance_id: string; instance_name: string; region: string; trust_domain: string}
  peers: Peer[]; catalog: Capability[]; routes: Record<string, string>; counts: {id: string; active: number}[]
}
type Transfer = {artifact_id: string; checksum_sha256: string; size_bytes: number; source_instance_id: string; destination_instance_id: string}
type RemoteRun = {
  id: string; task_id: string; peer_id: string; capability_reference: string; remote_workflow_id: string | null; correlation_id: string
  state: string; remote_events: number; tries: number; reconciled: boolean; source_reference: Transfer; result_reference: Transfer | null; error: string | null
}

function tone(state: string): StatusTone {
  if (state === 'CONNECTED' || state === 'COMPLETED') return 'healthy'
  if (state === 'REVOKED' || state === 'FAILED') return 'error'
  return state === 'DEGRADED' ? 'pending' : 'info'
}

export function RemoteExecutions({workflow, revision = 0}: {workflow: string; revision?: number}) {
  const status = useResource<{items: RemoteRun[]}>('/federation/executions/' + encodeURIComponent(workflow), revision)
  return <section className="panel stack" aria-label="Remote executions">
    <h2>Remote executions</h2>
    <PanelMessage error={status.error} pending={status.pending && !status.data}
      empty={status.data?.items.length === 0 ? 'No delegated tasks for this workflow.' : undefined}/>
    {status.data?.items.map(row => <details key={row.id} className="federation-run">
      <summary>{row.task_id} · {row.peer_id} <StatusIndicator tone={tone(row.state)}>{row.state}</StatusIndicator></summary>
      <Details items={[
        ['Capability', row.capability_reference],
        ['Remote workflow', row.remote_workflow_id ?? 'Awaiting acceptance'],
        ['Correlation', row.correlation_id],
        ['Verified remote events', row.remote_events],
        ['Retries', row.tries],
        ['Reconciled', row.reconciled ? 'Yes' : 'No'],
        ['Source artifact', row.source_reference.artifact_id],
        ['Source SHA-256', row.source_reference.checksum_sha256],
        ['Result artifact', row.result_reference?.artifact_id ?? 'Awaiting result'],
        ['Result SHA-256', row.result_reference?.checksum_sha256 ?? 'Awaiting result'],
        ['Verified bytes', row.source_reference.size_bytes + (row.result_reference?.size_bytes ?? 0)],
        ...(row.error ? [['Failure', row.error] as [string, string]] : []),
      ]}/>
    </details>)}
  </section>
}

export default function Federation() {
  const stream = useEvents(true, undefined, '/federation/events')
  const [tick, setTick] = useState(0)
  const [selected, select] = useState('')
  const [workflow, setWorkflow] = useState('')
  const [lookup, setLookup] = useState('')
  useEffect(() => {
    const clock = setInterval(() => setTick(value => value + 1), 7000)
    return () => clearInterval(clock)
  }, [])
  const status = useResource<FederationSnapshot>('/federation', tick + (stream.records[0]?.sequence ?? 0))
  const data = status.data
  const overview: Model = data ? {
    nodes: [{id: data.instance.instance_id, title: data.instance.instance_name, caption: 'Local instance', position: {x: 297, y: 22}},
      ...data.peers.map((peer, index) => ({id: peer.id, title: peer.id, caption: peer.region, status: peer.state,
        position: {x: 83 + (index % 3) * 214, y: 130 + Math.floor(index / 3) * 100}}))],
    edges: data.peers.map(peer => ({source: data.instance.instance_id, target: peer.id, slot: 'Direct peer trust'})),
  } : {nodes: [], edges: []}
  const peer = data?.peers.find(item => item.id === selected)
  return <>
    <PageHeader title="Federation" subtitle="Inspect direct peer trust, remote capabilities and verified transfers."/>
    <PanelMessage error={status.error} pending={status.pending && !data}/>
    {data && <>
      <div className="metric-grid federation-metrics" aria-label="Federation metrics">
        <MetricCard label="Connected peers" value={data.peers.filter(item => item.state === 'CONNECTED').length} detail={data.instance.region}/>
        <MetricCard label="Remote capabilities" value={data.catalog.length} detail="Verified catalog"/>
        <MetricCard label="Active delegations" value={data.counts.reduce((total, item) => total + item.active, 0)} detail="Local coordinator"/>
      </div>
      <div className="workspace">
        <section className="panel graph-panel"><h2>Federation topology</h2><Graph model={overview} onSelect={select}/></section>
        <ServiceInspector title={peer?.id ?? data.instance.instance_name} status={peer?.state ?? 'LOCAL'}
          tone={peer ? tone(peer.state) : 'info'}
          items={peer ? [['Trust domain', peer.trust_domain], ['Region', peer.region],
            ['Last verified', peer.last_seen ? new Date(peer.last_seen).toLocaleString() : 'Unobserved'],
            ['Handshake and catalog', peer.latency_ms === null ? 'Unmeasured' : peer.latency_ms + ' ms'],
            ['Active delegations', data.counts.find(item => item.id === peer.id)?.active ?? 0]]
            : [['Trust domain', data.instance.trust_domain], ['Region', data.instance.region]]}>
          <ul className="records" aria-label="Direct peers">{data.peers.map(item => <li key={item.id}>
            <button type="button" className="text-action" aria-pressed={peer?.id === item.id}
              onClick={() => select(item.id)}>{item.id}</button>
            <StatusIndicator tone={tone(item.state)}>{item.state}</StatusIndicator>
          </li>)}</ul>
        </ServiceInspector>
      </div>
      <section className="panel stack"><h2>Remote capability directory</h2>
        <PanelMessage empty={data.catalog.length === 0 ? 'No verified remote bindings are available.' : undefined}/>
        <ul className="records">{data.catalog.map(entry => <li key={entry.reference}>
          <span>{entry.capability_id}<small className="muted"> · {entry.instance_id} · {entry.service_version}</small></span>
          <span className="muted">{entry.classification}</span>
        </li>)}</ul>
      </section>
    </>}
    <section className="panel stack"><form className="toolbar" onSubmit={event => {event.preventDefault(); setLookup(workflow.trim())}}>
      <label>Workflow ID<input value={workflow} onChange={event => setWorkflow(event.target.value)}
        required pattern="[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"/></label>
      <button className="action tone-info">Inspect remote tasks</button>
    </form></section>
    {lookup && <RemoteExecutions workflow={lookup} revision={tick}/>}
    <EventTimeline records={stream.records} state={stream.connection} title="Federation events"/>
  </>
}
