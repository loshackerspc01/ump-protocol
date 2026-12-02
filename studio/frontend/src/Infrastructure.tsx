import {useState} from 'react'
import {useResource} from './api'
import {ActionButton, MetricCard, PageHeader, PanelMessage, ServiceInspector, StatusIndicator} from './components'

type Workload = {name: string; desired: number; ready: number; available: number; state: string; images: string[]}
type Inventory = {items: Workload[]; namespace: string; observed_at: string; partial: boolean}

export default function Infrastructure() {
  const [revision, refresh] = useState(0)
  const [selection, select] = useState('')
  const result = useResource<Inventory>('/infrastructure/deployments', revision)
  const rows = result.data?.items ?? []
  const chosen = rows.find(row => row.name === selection) ?? rows[0]
  return <>
    <PageHeader title="Infrastructure overview" subtitle="Observe the deployment state in the authorized Kubernetes namespace."
      action={<ActionButton onClick={() => refresh(value => value + 1)}>Refresh</ActionButton>}/>
    <PanelMessage error={result.error} pending={result.pending && !result.data}/>
    {result.data && <>
      <div className="metric-grid">
        <MetricCard label="Deployments" value={rows.length} detail={result.data.namespace}/>
        <MetricCard label="Ready replicas" value={rows.reduce((sum, row) => sum + row.ready, 0)} detail="Observed"/>
        <MetricCard label="Desired replicas" value={rows.reduce((sum, row) => sum + row.desired, 0)} detail="Declared"/>
        <MetricCard label="Last observation" value={new Date(result.data.observed_at).toLocaleTimeString()}
          detail={result.data.partial ? 'Partial Kubernetes page' : 'Namespace inventory'}/>
      </div>
      <div className="workspace">
        <section className="panel stack"><h2>Deployments</h2>
          <ul className="records">{rows.map(row => <li key={row.name}>
            <button type="button" className="text-action" aria-pressed={row.name === chosen?.name}
              onClick={() => select(row.name)}>{row.name}</button>
            <StatusIndicator tone={row.state === 'Ready' ? 'healthy' : 'pending'}>{row.ready}/{row.desired} · {row.state}</StatusIndicator>
          </li>)}</ul>
        </section>
        {chosen && <ServiceInspector title={chosen.name} status={chosen.state}
          tone={chosen.state === 'Ready' ? 'healthy' : 'pending'} items={[
            ['Ready', chosen.ready], ['Available', chosen.available], ['Desired', chosen.desired],
            ['Image digest', chosen.images.join(', ')],
          ]}/>}
      </div>
    </>}
  </>
}
