import {useCallback, useEffect, useMemo, useRef, useState} from 'react'
import type { FormEvent } from 'react'
import Graph from './Graph'
import {RemoteExecutions} from './Federation'
import type {FederationSnapshot} from './Federation'
import {readable, request, useEvents, useResource} from './api'
import {ActionButton, Details, EventTimeline, PageHeader, PanelMessage, ServiceInspector, StatusIndicator} from './components'
import {workflowGraph} from './design'
import type {Definition, Draft, Execution, Graph as GraphModel, Manifest, Mode, Page, Point, Reference, Session, Task} from './types'

type Validation = {valid: boolean; pending: string[]; errors: {task_id: string; message: string}[]}
type WorkflowRow = {id: string; status: string}
type DraftRow = {id: string; title: string; current_revision: number}

const starterLayout: Record<string, Point> = {extract: {x: 297, y: 19}, classify: {x: 83, y: 164},
  analyze: {x: 511, y: 164}, report: {x: 297, y: 301}}
const titles: Record<string, string> = {extract: 'Extractor', classify: 'Classifier', analyze: 'Analyzer', report: 'Report Generator'}

export function uuid() {
  // getRandomValues is also available on the isolated HTTP development origin.
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 15) | 64; bytes[8] = (bytes[8] & 63) | 128
  const s = Array.from(bytes, n => n.toString(16).padStart(2, '0')).join('')
  return [s.slice(0, 8), s.slice(8, 12), s.slice(12, 16), s.slice(16, 20), s.slice(20)].join('-')
}

function blank(): Draft {
  return {draft_id: uuid(), title: 'Untitled workflow', revision: 0, layout: {},
    definition: {workflow_id: uuid(), correlation_id: uuid(), timeout_seconds: 120, tasks: []}}
}

function taskGraph(tasks: Task[], layout: Draft['layout'], execution?: Execution | null): GraphModel {
  const depth = new Map<string, number>()
  for (let pass = 0; pass < tasks.length; pass++) {
    const ready = tasks.filter(task => !depth.has(task.task_id) &&
      Object.values(task.dependencies ?? {}).every(parent => depth.has(parent)))
    if (!ready.length) break
    ready.forEach(task => depth.set(task.task_id,
      Math.max(0, ...Object.values(task.dependencies ?? {}).map(parent => 1 + depth.get(parent)!))))
  }
  const byLevel = new Map<number, string[]>()
  for (const [id, level] of depth) byLevel.set(level, [...(byLevel.get(level) ?? []), id])
  const fallback = new Map<string, Point>()
  for (const [level, ids] of byLevel) ids.forEach((id, index) => {
    fallback.set(id, {x: 297 + (index - (ids.length - 1) / 2) * 200, y: 19 + level * 93})
  })
  return {
    nodes: tasks.map(task => ({id: task.task_id, title: titles[task.task_id] ?? task.task_id, caption: task.capability,
      position: Object.hasOwn(layout, task.task_id) ? layout[task.task_id] : fallback.get(task.task_id), status: execution?.tasks[task.task_id]?.state.replaceAll('_', ' ')})),
    edges: tasks.flatMap(task => Object.entries(task.dependencies ?? {}).map(([slot, source]) => ({source, target: task.task_id, slot}))),
  }
}

function download(definition: Definition) {
  const uri = URL.createObjectURL(new Blob([JSON.stringify(definition, null, 2)], {type: 'application/json'}))
  const link = document.createElement('a')
  link.href = uri; link.download = 'ump-workflow.json'; link.click()
  setTimeout(() => URL.revokeObjectURL(uri), 1000)
}

function TaskEditor({task, other, manifest, apply, remove}: {
  task: Task; other: Task[]; manifest?: Manifest; apply: (value: Task) => void; remove: () => void
}) {
  const [id, setId] = useState(task.task_id)
  const [capability, setCapability] = useState(task.capability)
  const [payload, setPayload] = useState(JSON.stringify(task.payload, null, 2))
  const [timeout, setTimeout] = useState(task.timeout_seconds)
  const [attempts, setAttempts] = useState(task.max_attempts)
  const [deps, setDeps] = useState(task.dependencies)
  const [customSlot, setSlot] = useState('')
  const [customSource, setSource] = useState('')
  const [error, setError] = useState('')
  const [contract, setContract] = useState<unknown>(null)
  useEffect(() => { setDeps(task.dependencies) }, [task.dependencies])
  const slots = Array.from(new Set([...Object.keys(deps), ...Object.keys(manifest?.manifest.dependencies ?? {})]))
  function update(event: FormEvent) {
    event.preventDefault()
    try {
      if (!/^[a-z][a-z0-9.-]{0,47}$/.test(id) || other.some(item => item.task_id === id)) throw new Error('Use a unique task identifier.')
      const parameters: unknown = JSON.parse(payload)
      if (!parameters || Array.isArray(parameters) || typeof parameters !== 'object') throw new Error('Parameters must be a JSON object.')
      const dependencies = Object.fromEntries(Object.entries(deps).filter(([, source]) => Boolean(source)))
      if (customSlot && customSource) dependencies[customSlot] = customSource
      apply({...task, task_id: id, capability, timeout_seconds: timeout, max_attempts: attempts,
        dependencies, payload: parameters as Task['payload'],
        ...(capability !== task.capability ? {target_service: undefined, service_version: undefined} : {}),
      })
      setSlot(''); setSource(''); setError('')
    } catch (error) { setError(readable(error)) }
  }
  return <form className="stack editor" onSubmit={update}>
    <label>Task identifier<input value={id} required onChange={e => setId(e.target.value)}/></label>
    <label>Capability ID<input value={capability} required onChange={e => setCapability(e.target.value)}/></label>
    {task.target_service && <p className="muted">Pinned to {task.target_service} / {task.service_version}</p>}
    {capability.startsWith('remote.') && <p className="muted">Set the classification to public-synthetic only for source text approved for cross-instance transfer.</p>}
    <label>Parameters (JSON)<textarea rows={4} value={payload} onChange={e => setPayload(e.target.value)}/></label>
    <div className="form-columns">
      <label>Timeout (seconds)<input type="number" min={1} max={60} value={timeout} required onChange={e => setTimeout(+e.target.value)}/></label>
      <label>Max attempts<input type="number" min={1} max={5} value={attempts} required onChange={e => setAttempts(+e.target.value)}/></label>
    </div>
    <fieldset><legend>Dependencies</legend>
      {slots.map(slot => <label key={slot}>{slot}<select value={deps[slot] ?? ''} onChange={e => setDeps({...deps, [slot]: e.target.value})}>
        <option value="">Unbound</option>{other.map(node => <option key={node.task_id}>{node.task_id}</option>)}
      </select></label>)}
      <label>Additional slot<input value={customSlot} onChange={e => setSlot(e.target.value)}/></label>
      <label>Source task<select value={customSource} onChange={e => setSource(e.target.value)}>
        <option value="">Select source</option>{other.map(node => <option key={node.task_id}>{node.task_id}</option>)}
      </select></label>
    </fieldset>
    {manifest && <button type="button" className="text-action" onClick={() => {
      const name = manifest.manifest.input_schema.split('/').pop()?.replace(/\.json$/, '')
      if (contract) setContract(null)
      else if (name) request('/contracts/' + encodeURIComponent(name)).then(setContract).catch(error => setError(readable(error)))
    }}>Inspect JSON contract</button>}
    {contract !== null && <pre>{JSON.stringify(contract, null, 2)}</pre>}
    <PanelMessage error={error}/>
    <div className="toolbar"><button className="action tone-healthy">Apply task properties</button>
      <ActionButton tone="error" onClick={remove}>Remove task</ActionButton></div>
  </form>
}

export function ArtifactPreview({reference, close}: {reference: Reference; close?: () => void}) {
  const item = useResource<{data: unknown}>('/artifacts/' + reference.artifact_id)
  return <section className="panel"><div className="heading-row"><h2>Artifact {reference.task_id}</h2>
    {close && <ActionButton onClick={close} tone="muted">Close artifact</ActionButton>}</div>
    <Details items={[['Output schema', reference.output_schema], ['SHA-256', <code>{reference.checksum_sha256}</code>],
      ['Execution ID', reference.execution_id], ['Size', reference.size_bytes + ' bytes']]}/>
    <PanelMessage error={item.error} pending={item.pending}/>{item.data && <pre>{JSON.stringify(item.data.data, null, 2)}</pre>}
  </section>
}

function RunMonitor({id, session}: {id: string; session: Session}) {
  const [refresh, setRefresh] = useState(0)
  const events = useEvents(true, id)
  const result = useResource<Execution>('/workflows/' + id, (events.records[0]?.sequence ?? 0) + refresh)
  const record = result.data
  const [artifact, setArtifact] = useState<Reference | null>(null)
  const [error, setError] = useState('')
  const [selected, select] = useState('')
  useEffect(() => {setArtifact(null); select('')}, [id])
  const graph = useMemo(() => taskGraph(record?.definition_tasks ?? [], record?.layout ?? {}, record), [record])
  return <>
    <div className="workspace">
      <section className="panel graph-panel"><h2>Execution DAG</h2>
        <PanelMessage error={result.error} pending={!record && result.pending}/>
        {record && <Graph model={graph} type="workflow" onSelect={select}/>}
      </section>
      <ServiceInspector title="Execution status" status={record?.status} tone={record?.status === 'FAILED' ? 'error' : 'info'}
        items={[['Workflow ID', id], ['Correlation ID', record?.correlation_id ?? 'Unavailable']]}>
        {record?.status === 'RUNNING' && session.role === 'developer' && <ActionButton tone="error" onClick={() =>
          request('/workflows/' + id + '/cancel', {method: 'POST', csrf: session.csrf})
            .then(() => setRefresh(value => value + 1)).catch(error => setError(readable(error)))}>Cancel execution</ActionButton>}
        <PanelMessage error={error}/>
        {record && <ul className="records">{Object.entries(record.tasks).map(([task, value]) => <li key={task}
          className={selected === task ? 'highlighted' : ''}>
          <span>{task} · {value.state.replaceAll('_', ' ')}</span>
          {value.error && <span className="error-text">{value.error.code}</span>}
          {value.artifact && <button className="text-action" type="button" onClick={() => setArtifact(value.artifact)}>
            Inspect {task} artifact</button>}</li>)}</ul>}
      </ServiceInspector>
    </div>
    {artifact && <ArtifactPreview reference={artifact} close={() => setArtifact(null)}/>}
    {session.features.federation && record?.definition_tasks.some(task => task.capability.startsWith('remote.')) &&
      <RemoteExecutions workflow={id} revision={(events.records[0]?.sequence ?? 0) + refresh}/>}
    <EventTimeline records={events.records} state={events.connection} title="Execution events" details/>
  </>
}

function DemoBuilder() {
  const [picked, setPicked] = useState('analyze')
  const task = workflowGraph.nodes.find(item => item.id === picked)
  const [note, setNote] = useState('No execution requested')
  const [contract, showContract] = useState(false)
  return <>
    <PageHeader title="Workflow builder" subtitle="Document analysis / draft revision 03"/>
    <div className="toolbar demo-toolbar">
      <ActionButton onClick={() => setNote('Demo DAG validated')}>Validate workflow</ActionButton>
      <ActionButton onClick={() => setNote('Demo draft stays in this workspace')}>Save draft</ActionButton>
      <ActionButton tone="info" onClick={() => setNote('Execution is available in the operational workspace')}>Request execution</ActionButton>
      <p role="status" className="muted">{note}</p>
    </div>
    <div className="workspace">
      <section className="panel graph-panel"><h2>Execution DAG</h2><p className="muted">Dependencies and artifact bindings</p>
        <Graph model={workflowGraph} type="workflow" exact onSelect={setPicked}/><p className="info-text fan-note">A → B + C → D&nbsp; / &nbsp;Fan-out and fan-in</p>
      </section>
      <ServiceInspector title={picked === 'analyze' ? 'Statistical Analyzer' : task?.title ?? 'Task properties'} className="workflow-inspector"
        status={picked === 'analyze' ? 'Missing capability' : 'Demo capability'} tone={picked === 'analyze' ? 'pending' : 'info'}
        items={[['Capability ID', task?.caption], ['Input binding', picked === 'extract' ? 'Document input' : 'Extractor.output.artifact'],
          ['Timeout', '30 seconds'], ['Permissions', 'Read authorized artifacts only']]}>
        {picked === 'analyze' && <p className="pending-text">Provisioning requires approval</p>}
        <button className="text-action" type="button" onClick={() => showContract(!contract)}>Inspect JSON contract&nbsp; →</button>
        {contract && <pre>{JSON.stringify({capability: task?.caption, profile: 'demo'}, null, 2)}</pre>}
      </ServiceInspector>
    </div>
    <section className="panel validation"><h2>Validation</h2><p className="healthy-text">DAG is acyclic · input bindings defined</p>
      <p className="pending-text">Pending: statistics.analyze must be provisioned and independently authorized.</p></section>
  </>
}

export default function Builder({mode, session}: {mode: Mode; session?: Session}) {
  return mode === 'demo' ? <DemoBuilder/> : session && <OperationalBuilder session={session}/>
}

function OperationalBuilder({session}: {session: Session}) {
  const canEdit = session.role === 'developer'
  const [draft, setDraft] = useState<Draft>(blank)
  const [selected, select] = useState('')
  const [picked, setPicked] = useState('')
  const [execution, setExecution] = useState(new URLSearchParams(location.search).get('execution') ?? '')
  const [refresh, setRefresh] = useState(0)
  const [revisionId, setRevision] = useState('')
  const [validation, setValidation] = useState<Validation | null>(null)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const submission = useRef<{id: string; draft: Draft} | null>(null)
  const manifests = useResource<Page<Manifest>>('/services?limit=60', refresh)
  const federation = useResource<FederationSnapshot>(session.features.federation ? '/federation' : null, refresh)
  function route(capability: string) {
    const kind = capability.slice('remote.'.length)
    const data = federation.data
    const instance = data?.routes[kind]
    return data?.catalog.find(entry => entry.instance_id === instance && entry.capability_id === 'federation.' + kind)
  }
  const drafts = useResource<Page<DraftRow>>('/drafts', refresh)
  const runs = useResource<Page<WorkflowRow>>('/workflows', refresh)
  const revisions = useResource<{items: {revision: number}[]}>(draft.revision ? '/drafts/' + draft.draft_id + '/revisions' : null, refresh)
  const currentTask = draft.definition.tasks.find(task => task.task_id === selected)
  const binding = manifests.data?.items.find(item => item.capability === currentTask?.capability && (!currentTask.target_service
    || item.service_id === currentTask.target_service && item.version === currentTask.service_version))
  const graph = useMemo(() => taskGraph(draft.definition.tasks, draft.layout), [draft.definition.tasks, draft.layout])

  function change(next: Draft) {
    submission.current = null
    setDraft(next); setValidation(null); setNotice('Unsaved changes')
  }
  function useStarter(factory: boolean) {
    const find = (name: string) => manifests.data?.items.find(item => item.capability === name)
    const make = (id: string, capability: string, dependencies: Task['dependencies'], payload = {}): Task => {
      const existing = find(capability)
      if (!existing && capability !== 'factory.statistics') throw new Error('Required sample services are not registered.')
      return {task_id: id, capability, ...(existing ? {target_service: existing.service_id, service_version: existing.version} : {}),
        dependencies, payload, timeout_seconds: 30, max_attempts: 1}
    }
    try {
      const current = blank()
      const extract = make('extract', 'sample.extractor', {}, {text: ''})
      current.title = factory ? 'Factory statistics workflow' : 'Document analysis'
      if (factory) current.definition.timeout_seconds = 240
      current.definition.tasks = factory ? [
        extract, make('normalize', 'sample.normalize-text', {source: 'extract'}),
        make('analyze', 'factory.statistics', {source: 'normalize'}), make('report', 'sample.report-generator', {statistics: 'analyze'}),
      ] : [extract, make('classify', 'sample.classifier', {source: 'extract'}),
        make('analyze', 'sample.analyzer', {source: 'extract'}), make('report', 'sample.aggregator', {analysis: 'analyze', label: 'classify'})]
      current.layout = factory ? {extract: {x: 297, y: 19}, normalize: {x: 297, y: 112},
        analyze: {x: 297, y: 205}, report: {x: 297, y: 298}} : starterLayout
      change(current); select('extract'); setError('')
    } catch (error) {setError(readable(error))}
  }

  function addTask() {
    const service = manifests.data?.items.find(item => item.service_id + '@' + item.version === picked)
    if (!service || (service.capability.startsWith('remote.') && !route(service.capability))) return
    const id = service.service_id + '-' + uuid().slice(0, 5)
    const task = {task_id: id, capability: service.capability, dependencies: {}, payload: {},
      timeout_seconds: service.capability.startsWith('remote.') ? 45 : 20, max_attempts: 1, target_service: service.service_id, service_version: service.version}
    change({...draft, definition: {...draft.definition, tasks: [...draft.definition.tasks, task]}}); select(id)
  }

  function apply(task: Task) {
    if (!currentTask) return
    const old = currentTask.task_id
    const tasks = draft.definition.tasks.map(item => item.task_id === old ? task : {...item,
      dependencies: Object.fromEntries(Object.entries(item.dependencies).map(([slot, upstream]) => [slot, upstream === old ? task.task_id : upstream]))})
    const layout = {...draft.layout}
    if (old !== task.task_id && layout[old]) {layout[task.task_id] = layout[old]; delete layout[old]}
    change({...draft, definition: {...draft.definition, tasks}, layout}); select(task.task_id)
  }

  function remove() {
    if (!currentTask) return
    const id = currentTask.task_id
    const tasks = draft.definition.tasks.filter(item => item.task_id !== id).map(item => ({...item,
      dependencies: Object.fromEntries(Object.entries(item.dependencies).filter(([, source]) => source !== id))}))
    const layout = {...draft.layout}; delete layout[id]
    change({...draft, definition: {...draft.definition, tasks}, layout}); select('')
  }

  const selectTask = useCallback((id: string) => select(id), [])
  function link(source: string, target: string) {
    if (source === target) {setError('A task cannot depend on itself.'); return}
    const task = draft.definition.tasks.find(item => item.task_id === target)
    if (!task) return
    const service = manifests.data?.items.find(item => item.capability === task.capability)
    const slot = Object.keys(service?.manifest.dependencies ?? {}).find(name => !task.dependencies[name])
    if (!slot) {setError('Select the destination task and assign an input slot in Dependencies.'); return}
    setError('')
    change({...draft, definition: {...draft.definition, tasks: draft.definition.tasks.map(item =>
      item.task_id === target ? {...item, dependencies: {...item.dependencies, [slot]: source}} : item)}})
  }

  async function action(kind: 'validate' | 'save' | 'execute') {
    setBusy(true); setError('')
    try {
      const csrf = session.csrf
      if (kind === 'validate') {
        const result = await request<Validation>('/validate', {method: 'POST', body: draft.definition, csrf})
        setValidation(result); setNotice(result.valid ? 'Workflow validated by Studio' : 'Validation failed')
        return
      }
      let saved = kind === 'execute' ? submission.current?.draft : undefined
      if (!saved) {
        saved = await request<Draft>('/drafts', {method: 'POST', body: draft, csrf})
        setDraft(saved); setRefresh(value => value + 1)
      }
      if (kind === 'execute') {
        const receipt = submission.current ?? {id: uuid(), draft: saved}
        submission.current = receipt
        const submitted = await request<{workflow_id: string}>('/drafts/' + saved.draft_id + '/execute', {
          method: 'POST', csrf, body: {revision: saved.revision, submission_id: receipt.id},
        })
        submission.current = null
        setExecution(submitted.workflow_id); setNotice('Execution requested')
      } else {
        submission.current = null
        setNotice('Draft saved')
      }
    } catch (error) {setError(readable(error))}
    finally {setBusy(false)}
  }

  async function load(id: string, revision?: string) {
    if (!id) return
    try {
      let current = await request<Draft>('/drafts/' + id)
      if (revision && Number(revision) !== current.revision) {
        const historical = await request<Draft>('/drafts/' + id + '?revision=' + revision)
        current = {...historical, revision: current.revision}
      }
      submission.current = null
      setDraft(current); setNotice(revision ? 'Historical content loaded as an editable draft' : 'Draft loaded')
      select(current.definition.tasks[0]?.task_id ?? ''); setValidation(null); setError('')
    } catch (error) {setError(readable(error))}
  }

  async function importFile(file?: File) {
    if (!file) return
    try {
      if (file.size > 65536) throw new Error('Workflow files are limited to 64 KiB.')
      const doc = JSON.parse(await file.text()) as Definition
      await request('/validate', {method: 'POST', csrf: session.csrf, body: doc})
      change({...blank(), title: file.name.replace(/\.json$/i, ''), definition: doc}); select(doc.tasks[0]?.task_id ?? '')
      setError('')
    } catch (error) {setError(readable(error))}
  }

  return <>
    <PageHeader title={execution ? 'Workflow execution' : 'Workflow builder'} subtitle={execution ? execution : draft.title +
      (draft.revision ? ' / draft revision ' + String(draft.revision).padStart(2, '0') : ' / unsaved draft')}/>
    <div className="toolbar">
      <label className="inline">Execution<select value={execution} onChange={e => setExecution(e.target.value)}>
        <option value="">Edit draft</option>{execution && !runs.data?.items.some(item => item.id === execution) &&
          <option value={execution}>{execution}</option>}
        {runs.data?.items.map(item => <option value={item.id} key={item.id}>{item.id.slice(0, 8)} · {item.status}</option>)}
      </select></label>
      <ActionButton onClick={() => {setExecution(''); setRefresh(value => value + 1)}}>Return to builder</ActionButton>
      <PanelMessage error={runs.error}/>
    </div>
    {execution ? <RunMonitor id={execution} session={session}/> : <>
      <div className="toolbar">
        <ActionButton disabled={!canEdit || busy || !draft.definition.tasks.length} onClick={() => void action('validate')}>Validate workflow</ActionButton>
        <ActionButton disabled={!canEdit || busy || !draft.definition.tasks.length} onClick={() => void action('save')}>Save draft</ActionButton>
        <ActionButton tone="info" disabled={!canEdit || busy || !validation?.valid} onClick={() => void action('execute')}>Request execution</ActionButton>
        {notice && <p className="muted" role="status">{notice}</p>}
      </div>
      <div className="toolbar editor-tools">
        <label className="inline">Draft title<input disabled={!canEdit} value={draft.title} onChange={e => change({...draft, title: e.target.value})}/></label>
        <ActionButton disabled={!canEdit} onClick={() => {change(blank()); select('')}}>New draft</ActionButton>
        <ActionButton disabled={!canEdit} onClick={() => useStarter(false)}>Document workflow</ActionButton>
        {session.features.factory && <ActionButton disabled={!canEdit} onClick={() => useStarter(true)}>Factory workflow</ActionButton>}
        <label className="inline">Saved draft<select aria-label="Saved draft" value={draft.revision ? draft.draft_id : ''}
          onChange={e => void load(e.target.value)}>
          <option value="">Select draft</option>{drafts.data?.items.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
        </select></label>
        {!!revisions.data?.items.length && <><label className="inline">Revision<select value={revisionId} onChange={e => setRevision(e.target.value)}>
          <option value="">Select revision</option>{revisions.data.items.map(item => <option key={item.revision}>{item.revision}</option>)}
        </select></label><ActionButton disabled={!revisionId} onClick={() => void load(draft.draft_id, revisionId)}>Load revision</ActionButton></>}
      </div>
      <div className="toolbar editor-tools">
        <label className="inline">Registered service<select value={picked} disabled={!canEdit} onChange={e => setPicked(e.target.value)}>
          <option value="">Select service</option>{manifests.data?.items.map(item => {
            const remote = item.capability.startsWith('remote.')
            const binding = remote ? route(item.capability) : undefined
            return <option key={item.service_id + item.version} value={item.service_id + '@' + item.version}
              disabled={remote && !binding}>{item.service_id} / {item.version}{binding ? ' · ' + binding.instance_id : ''}</option>
          })}</select></label>
        <ActionButton onClick={addTask} disabled={!canEdit || !picked || draft.definition.tasks.length >= 24}>Add task</ActionButton>
        {canEdit && <label className="file-label">Import JSON<input type="file" accept=".json,application/json" onChange={e => {
          void importFile(e.target.files?.[0]); e.target.value = ''
        }}/></label>}
        <ActionButton tone="info" disabled={!draft.definition.tasks.length} onClick={() => download(draft.definition)}>Export JSON</ActionButton>
        <label className="inline">Workflow timeout<input type="number" min={2} max={300} disabled={!canEdit}
          value={draft.definition.timeout_seconds} onChange={e => change({...draft, definition: {...draft.definition, timeout_seconds: +e.target.value}})}/></label>
      </div>
      <PanelMessage error={error || manifests.error || drafts.error}/>
      <div className="workspace">
        <section className="panel graph-panel"><h2>Execution DAG</h2><p className="muted">Dependencies and artifact bindings</p>
          <Graph model={graph} type="workflow" edit={canEdit} onSelect={selectTask} onLink={link}
            onMove={(id, point) => setDraft(value => ({...value, layout: {...value.layout, [id]: point}}))}/></section>
        <section className="panel inspector"><h2>Task properties</h2>{currentTask ?
          canEdit ? <TaskEditor key={currentTask.task_id} task={currentTask}
              other={draft.definition.tasks.filter(task => task.task_id !== currentTask.task_id)}
              manifest={binding} apply={apply} remove={remove}/> :
            <Details items={[['Capability ID', currentTask.capability], ['Timeout', currentTask.timeout_seconds + ' s']]}/> :
          <p className="muted">Select a node to inspect its properties.</p>}</section>
      </div>
      <section className="panel validation"><h2>Validation</h2>
        {validation ? <>
          <StatusIndicator tone={validation.valid ? 'healthy' : 'error'}>{validation.valid ? 'DAG validated' : 'Validation failed'}</StatusIndicator>
          {!!validation.pending.length && <p className="pending-text">Factory approval required for {validation.pending.join(', ')}.</p>}
          {validation.errors.map(item => <p className="error-text" key={item.task_id + item.message}>{item.task_id} · {item.message}</p>)}
        </> : <p className="muted">Validate the workflow before requesting execution.</p>}
      </section>
    </>}
  </>
}
