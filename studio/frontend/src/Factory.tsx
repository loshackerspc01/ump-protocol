import {useState} from 'react'
import {readable, request, useEvents, useResource} from './api'
import {ActionButton, Details, FactoryStage, PageHeader, PanelMessage, StatusIndicator} from './components'
import {lifecycle} from './design'
import type {FactoryItem, FactoryRequest, Mode, Page, Session} from './types'

export function ApprovalPanel({item, demo, session, refresh}: {
  item: FactoryRequest | null; demo: boolean; session?: Session; refresh: () => void
}) {
  const [review, setReview] = useState<'grant' | 'deny' | null>(null)
  const [token, setToken] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [evidence, setEvidence] = useState<unknown | null>(null)
  const specification = item?.candidate?.specification
  const image = item?.deployment?.manifest ?? specification?.manifest
  const permissions = specification?.request?.required_permissions
  const network = specification?.request?.security_constraints?.network
  const imageName = image?.service_id && image?.service_version ? image.service_id + ':' + image.service_version : 'Unavailable'
  const authorized = item?.validation?.passed && !item.approval
  const digest = item?.validation?.image_digest
  const state = demo ? 'AWAITING APPROVAL' : item?.approval ? (item.approval.granted ? 'APPROVED' : 'REJECTED') :
    authorized ? 'AWAITING APPROVAL' : item?.state ?? 'NO REQUEST SELECTED'
  async function submit() {
    if (!item || !digest || !session || !review) return
    setBusy(true); setNotice('')
    try {
      await request('/factory/requests/' + item.id + '/decision',
        {method: 'POST', body: {image_digest: digest, grant: review === 'grant'}, csrf: session.csrf, approval: token})
      setNotice('Decision recorded by Factory Policy.'); setReview(null); refresh()
    } catch (error) { setNotice(readable(error)) }
    finally { setBusy(false); setToken('') }
  }
  return <section className="panel inspector approval-panel">
    <h2>Review deployment</h2><StatusIndicator tone={state === 'APPROVED' ? 'healthy' : 'pending'}>{state}</StatusIndicator>
    {(demo || item) && <>
      <Details items={[
        ['Capability', demo ? 'statistics.analyze' : item?.capability],
        ['Candidate image', demo ? 'statistics-service:0.1.0' : imageName],
        ['Image digest', demo ? 'sha256:example… (demo)' : <code>{item?.build?.image_digest ?? 'Unavailable'}</code>],
        ['Requested permissions', demo ? <>Read workflow-scoped artifacts<span className="demo-network">Network: denied by default</span></> :
          permissions ? <>{permissions.length ? permissions.join(', ') : 'No additional permissions'}
            {specification?.artifact_access && <><br/>Artifact access: {specification.artifact_access}</>}
            {network && <><br/>Network: {network}</>}</> : 'Awaiting candidate specification'],
        ['Validation evidence', <button className="text-action info-text" type="button"
          disabled={!demo && !item?.validation}
          onClick={() => setEvidence(evidence ? null : demo ? {source: 'Demo workspace'} : item?.validation?.report ?? {})}>
          Contract report · SBOM · scan</button>],
      ]}/>
      {evidence !== null && <div className="evidence"><pre>{JSON.stringify(evidence, null, 2)}</pre>
        {item?.validation && <a className="text-action info-text" href={'/api/v1/studio/factory/requests/' + item.id + '/sbom'}
          download>Download SBOM</a>}</div>}
      <p className="pending-text">{authorized || demo ? 'Independent authorization required' :
        item?.approval ? 'Decision recorded by Policy Engine' : 'Independent validation required'}</p>
      <ActionButton tone="info" disabled={!demo && (!authorized || session?.role !== 'approver')}
        onClick={() => { if (demo) setNotice('Demo review. Switch to the operational workspace to review an owned request.')
          else setReview(review === 'grant' ? null : 'grant') }}>Review approval</ActionButton>
      <button className="bare muted" type="button" disabled={!demo && (!authorized || session?.role !== 'approver')}
        onClick={() => demo ? setNotice('Demo review closed.') : setReview(review === 'deny' ? null : 'deny')}>Reject candidate</button>
      {review && <form className="stack" onSubmit={event => {event.preventDefault(); void submit()}}>
        <label>Factory operator credential<input autoComplete="off" type="password" value={token}
          onChange={event => setToken(event.target.value)} required/></label>
        <button className="action tone-info" disabled={busy}>
          {review === 'grant' ? 'Confirm exact image approval' : 'Confirm rejection'}</button>
        <ActionButton tone="muted" onClick={() => {setReview(null); setToken('')}}>Cancel review</ActionButton>
      </form>}
      {notice && <p role="status" className="muted">{notice}</p>}
    </>}
  </section>
}

export default function Factory({mode, session, view = 'factory'}: {mode: Mode; session?: Session; view?: string}) {
  const demo = mode === 'demo'
  const enabled = !!session?.features.factory
  const [picked, setPicked] = useState(new URLSearchParams(location.search).get('request') ?? '')
  const [refresh, setRefresh] = useState(0)
  const stream = useEvents(!demo && enabled)
  const changed = (stream.records[0]?.sequence ?? 0) + refresh
  const requests = useResource<Page<FactoryItem>>(demo || !enabled ? null : '/factory/requests', changed)
  const id = picked || requests.data?.items[0]?.id
  const detail = useResource<FactoryRequest>(demo || !enabled || !id ? null : '/factory/requests/' + id, changed)
  const value = detail.data
  const title = view === 'approvals' ? 'Approvals' : view === 'deployments' ? 'Deployments' : 'Dynamic Service Factory'
  const states = demo ? Array.from({length: 9}, (_, i) => i < 6 ? 'Completed' : i === 6 ? 'Awaiting approval' : 'Pending') : [
    value && value.state !== 'REQUESTED' ? 'Completed' : 'Pending', value?.candidate ? 'Completed' : 'Pending',
    value?.candidate ? 'Completed' : 'Pending', value?.build ? 'Completed' : 'Pending',
    value?.validation ? (value.validation.passed ? 'Completed' : 'Failed') : 'Pending',
    value?.validation?.report.security?.status ?? 'Pending',
    value?.approval ? (value.approval.granted ? 'Approved' : 'Rejected') : value?.validation?.passed ? 'Awaiting approval' : 'Pending',
    value?.deployment?.state ?? 'Pending', value?.state === 'AVAILABLE' ? 'Completed' : 'Pending',
  ]
  return <>
    <PageHeader title={title} subtitle={demo ? 'Capability request CAP-0042 / statistics.analyze' :
      value ? 'Capability request ' + value.id + ' / ' + value.capability : 'Inspect provisioning and independent approval.'}/>
    {!demo && enabled && <div className="toolbar">
      <label className="inline">Capability request<select aria-label="Capability request" value={id ?? ''} onChange={e => setPicked(e.target.value)}>
        {!id && <option value="">No owned requests</option>}
        {picked && !requests.data?.items.some(item => item.id === picked) && <option value={picked}>{picked}</option>}
        {requests.data?.items.map(item => <option value={item.id} key={item.id}>{item.capability} · {item.state} · {item.id.slice(0, 8)}</option>)}
      </select></label><ActionButton onClick={() => setRefresh(x => x + 1)}>Refresh</ActionButton>
    </div>}
    {!demo && <PanelMessage error={!enabled ? 'Factory is not configured for this Studio instance.' : requests.error || detail.error}
      pending={requests.pending || detail.pending} empty={!value && enabled ? 'No owned capability requests.' : undefined}/>}
    {(demo || value) && <div className="workspace factory-workspace">
      <section className="panel lifecycle"><h2>Provisioning lifecycle</h2>
        <p className="muted">{demo ? 'Candidate image • approval required' :
          value?.validation?.passed && !value.approval ? 'Candidate image • approval required' : 'Factory execution evidence'}</p>
        <ol>{lifecycle.map((label, index) => <FactoryStage key={label} label={label} index={index} state={states[index]}/>)}</ol>
        {!demo && value?.workflow_id && <a className="text-action" href={'/operate/workflows?execution=' + value.workflow_id}>Open related workflow →</a>}
      </section>
      <ApprovalPanel key={id ?? 'demo'} demo={demo} item={value} session={session} refresh={() => setRefresh(x => x + 1)}/>
    </div>}
    <section className="panel trust"><h2>Trust boundary</h2>
      <p className="muted">Factory cannot approve or deploy its own candidate. The UI delegates actions to authorized UMP APIs.</p></section>
  </>
}
