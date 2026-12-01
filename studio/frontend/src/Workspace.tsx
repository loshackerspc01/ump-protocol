import {useEffect, useState} from 'react'
import {readable, request, useEvents, useResource} from './api'
import {ActionButton, Details, EventTimeline, PageHeader, PanelMessage, ResourceMonitor, ServiceInspector, StatusIndicator} from './components'
import {ArtifactPreview, uuid} from './Builder'
import type {Manifest, Page, Reference, Session} from './types'

export function Services() {
  const [offset, setOffset] = useState(0)
  const [filter, setFilter] = useState('')
  const [selected, setSelected] = useState<Manifest | null>(null)
  const result = useResource<Page<Manifest>>('/services?offset=' + offset)
  const items = result.data?.items.filter(item => (item.service_id + ' ' + item.capability).toLowerCase().includes(filter.toLowerCase()))
  const item = selected ?? items?.[0]
  return <><PageHeader title="Microservices" subtitle="Discover versioned capabilities published in UMP Registry."/>
    <PanelMessage error={result.error} pending={result.pending}/>
    <div className="workspace">
      <section className="panel stack"><h2>Registry inventory</h2>
        <label>Filter this page<input value={filter} onChange={e => setFilter(e.target.value)} placeholder="Service or capability"/></label>
        {items?.length ? <ul className="records">{items.map(service => <li key={service.service_id + service.version}>
          <button className="text-action" type="button" onClick={() => setSelected(service)}>{service.service_id}</button>
          <span className="muted">{service.version} · {service.capability}</span></li>)}</ul> :
          <PanelMessage empty="No matching services."/>}
        <div className="toolbar"><ActionButton disabled={!offset} onClick={() => {setOffset(Math.max(0, offset - 25)); setSelected(null)}}>Previous page</ActionButton>
          <ActionButton disabled={result.data?.next_offset == null} onClick={() => {
            setOffset(result.data?.next_offset ?? offset); setSelected(null)
          }}>Next page</ActionButton></div>
      </section>
      <ServiceInspector title={item?.service_id ?? 'Service inspector'} status={item && 'Registered'} items={item ? [
        ['Capability', item.capability], ['Service version', item.version], ['Input contract', item.manifest.input_schema],
        ['Output contract', item.manifest.output_schema], ['Idempotency', item.manifest.idempotency],
        ['Managed image digest', item.image_digest ?? 'Not published'],
      ] : []}/>
    </div>
  </>
}

export function Artifacts() {
  const [offset, setOffset] = useState(0)
  const [reference, select] = useState<Reference | null>(null)
  const result = useResource<Page<Reference>>('/artifacts?offset=' + offset)
  return <><PageHeader title="Artifacts" subtitle="Inspect persisted results within your workflow scope."/>
    <section className="panel stack"><h2>Available artifacts</h2>
      <PanelMessage error={result.error} pending={result.pending} empty={!result.data?.items.length ? 'No authorized artifacts.' : undefined}/>
      <ul className="records">{result.data?.items.map(item => <li key={item.artifact_id}>
        <button className="text-action" type="button" onClick={() => select(item)}>{item.task_id} · {item.artifact_id.slice(0, 8)}</button>
        <span className="muted">{item.size_bytes} bytes · {item.output_schema.split('/').pop()}</span></li>)}</ul>
      <div className="toolbar"><ActionButton disabled={!offset} onClick={() => setOffset(Math.max(0, offset - 25))}>Previous page</ActionButton>
        <ActionButton disabled={result.data?.next_offset == null} onClick={() => setOffset(result.data?.next_offset ?? offset)}>Next page</ActionButton></div>
    </section>
    {reference && <ArtifactPreview reference={reference} close={() => select(null)}/>}
  </>
}

export function Cognitive({session}: {session: Session}) {
  const [instruction, setInstruction] = useState('')
  const [document, setDocument] = useState('')
  const [id, setId] = useState('')
  const [tick, setTick] = useState(0)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const result = useResource<Record<string, unknown>>(id ? '/cognitive/requests/' + id : null, tick)
  useEffect(() => {
    if (!id || ['COMPLETED', 'PARTIALLY_COMPLETED', 'FAILED', 'CANCELLED', 'EXPIRED', 'WAITING_CLARIFICATION'].includes(String(result.data?.state))) return
    const clock = setTimeout(() => setTick(tick + 1), 1800)
    return () => clearTimeout(clock)
  }, [id, tick, result.data?.state])
  return <><PageHeader title="AI Workspace" subtitle="Submit a scoped analysis request to Cognitive Core."/>
    {!session.features.cognitive ? <PanelMessage error="Cognitive Core is not configured."/> :
      <section className="panel"><form className="stack narrow" onSubmit={event => {
        event.preventDefault(); setBusy(true); setError('')
        request<{request_id: string}>('/cognitive/requests', {method: 'POST', csrf: session.csrf,
          body: {request_id: uuid(), session_id: uuid(), user_input: instruction, document_text: document, language: 'en'}})
          .then(result => setId(result.request_id)).catch(error => setError(readable(error))).finally(() => setBusy(false))
      }}>
        <label>Instruction<textarea value={instruction} required maxLength={1200} rows={3} onChange={e => setInstruction(e.target.value)}/></label>
        <label>Document text<textarea value={document} required maxLength={4096} rows={7} onChange={e => setDocument(e.target.value)}/></label>
        <button className="action tone-info" disabled={session.role !== 'developer' || busy}>Request analysis</button>
        <PanelMessage error={error}/>
      </form></section>}
    {id && <section className="panel stack"><h2>Cognitive request</h2><PanelMessage error={result.error} pending={result.pending && !result.data}/>
      {result.data && <><StatusIndicator tone="info">{String(result.data.state)}</StatusIndicator>
        <pre>{JSON.stringify({objective: result.data.objective, evaluation: result.data.evaluation, response: result.data.response}, null, 2)}</pre></>}
    </section>}
  </>
}

export function Memory({session}: {session: Session}) {
  const memory = useResource<{memories: unknown[]}>(session.features.cognitive ? '/cognitive/memory' : null)
  const [query, setQuery] = useState('')
  const [hits, setHits] = useState<unknown[] | null>(null)
  const [error, setError] = useState('')
  return <><PageHeader title="Memory & Knowledge" subtitle="Read consented records and search your authorized documents."/>
    {!session.features.cognitive ? <PanelMessage error="Cognitive Core is not configured."/> : <>
      <section className="panel stack"><h2>Consented memory</h2>
        <PanelMessage error={memory.error} pending={memory.pending} empty={!memory.data?.memories.length ? 'No authorized memory records.' : undefined}/>
        {!!memory.data?.memories.length && <pre>{JSON.stringify(memory.data.memories, null, 2)}</pre>}
      </section>
      <section className="panel"><form className="stack narrow" onSubmit={event => {
        event.preventDefault(); setError(''); setHits(null)
        request<{matches: unknown[]}>('/cognitive/knowledge/search', {method: 'POST', csrf: session.csrf, body: {query}})
          .then(value => setHits(value.matches)).catch(error => setError(readable(error)))
      }}><h2>Knowledge search</h2>
        <label>Query<input value={query} required maxLength={200} onChange={e => setQuery(e.target.value)}/></label>
        <button className="action tone-info">Search knowledge</button>
        <PanelMessage error={error} empty={hits?.length === 0 ? 'No authorized matches.' : undefined}/>
      </form>{!!hits?.length && <pre>{JSON.stringify(hits, null, 2)}</pre>}</section>
    </>}
  </>
}

export function Adaptive({session}: {session: Session}) {
  const [resource, select] = useState('recommendations')
  const data = useResource<Record<string, unknown>>(session.features.adaptive ? '/adaptive/' + resource : null)
  return <><PageHeader title="Adaptive Intelligence" subtitle="Inspect recommendations and verified operational evidence."/>
    {!session.features.adaptive ? <PanelMessage error="Adaptive Runtime is not configured."/> :
      <section className="panel stack"><label>Adaptive resource<select value={resource} onChange={e => select(e.target.value)}>
        <option value="recommendations">Recommendations</option><option value="procedures">Procedures</option>
        <option value="performance">Performance</option><option value="experiences">Experiences</option>
        <option value="promotions">Promotion history</option>
      </select></label><PanelMessage error={data.error} pending={data.pending}/>
      {data.data && <pre>{JSON.stringify(data.data, null, 2)}</pre>}</section>}
  </>
}

export function Observability({security = false}: {security?: boolean}) {
  const stream = useEvents(true)
  const [filter, setFilter] = useState('')
  const [revision, setRevision] = useState(0)
  const [cursor, setCursor] = useState(0)
  const audit = useResource<{items: {sequence: number; operation: string; actor: string; created_at: string}[]; next_after: number}>(
    security ? '/audit?after=' + cursor : null, revision)
  const metrics = useResource<{active_workflows: number; mean_workflow_seconds: number}>(security ? null : '/metrics',
    (stream.records[0]?.sequence ?? 0) + revision)
  const events = stream.records.filter(event => [event.type, event.source, event.correlation_id].join(' ').includes(filter))
  return <><PageHeader title={security ? 'Security & Audit' : 'Observability'} subtitle="Inspect authorized operational events and their correlation identifiers."/>
    <div className="toolbar"><label className="inline">Filter events<input value={filter} onChange={e => setFilter(e.target.value)}/></label>
      <ActionButton onClick={() => setRevision(revision + 1)}>Refresh</ActionButton></div>
    {security ? <section className="panel stack"><h2>Studio audit</h2>
      <PanelMessage error={audit.error} pending={audit.pending} empty={!audit.data?.items.length ? 'No Studio operations recorded.' : undefined}/>
      <ul className="records">{audit.data?.items.map(row => <li key={row.sequence}>
        <span>{row.operation}</span><span className="muted">{row.actor} · {new Date(row.created_at).toLocaleString()}</span></li>)}</ul>
      <ActionButton disabled={!audit.data?.items.length} onClick={() => setCursor(audit.data?.next_after ?? cursor)}>Next entries</ActionButton>
    </section> : <><PanelMessage error={metrics.error}/><ResourceMonitor metrics={metrics.data ?? undefined}/></>}
    <EventTimeline records={events} state={stream.connection} details/>
  </>
}

export function Settings({session, onLogout}: {session: Session; onLogout: () => void}) {
  const [error, setError] = useState('')
  return <><PageHeader title="Settings" subtitle="Review your local operational identity."/>
    <section className="panel stack"><Details items={[['Instance', 'local'], ['Identity', session.actor],
      ['Owner', session.owner], ['Role', session.role]]}/>
      <ActionButton onClick={() => request('/session', {method: 'DELETE', csrf: session.csrf})
        .then(onLogout).catch(error => setError(readable(error)))}>Sign out</ActionButton>
      <PanelMessage error={error}/>
    </section></>
}
