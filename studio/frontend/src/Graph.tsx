import { useEffect, useMemo, useRef, useState } from 'react'
import { BaseEdge, Controls, Handle, Position, ReactFlow, applyNodeChanges } from '@xyflow/react'
import type { Edge, EdgeProps, Node, NodeProps, ReactFlowInstance } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import type { Graph as Model, GraphNode, Point } from './types'

type Data = GraphNode & {edit: boolean; select?: (id: string) => void}
type CardNode = Node<Data, 'service' | 'workflow'>
type PortEdge = Edge<{bend?: number; slot?: string}, 'artifact'>

export function ServiceNode({id, data, selected}: NodeProps<CardNode>) {
  return <div className={'graph-card' + (selected && data.edit ? ' is-selected' : '')}>
    <Handle className={data.edit ? 'editable-port' : 'invisible-port'} type="target" position={Position.Top} />
    <button type="button" onClick={() => data.select?.(id)} aria-label={data.title}>
      <strong>{data.title}</strong><small title={data.caption}>{data.caption}</small>
      {data.status && <span className="graph-node-status">{data.status}</span>}
    </button>
    <Handle className={data.edit ? 'editable-port' : 'invisible-port'} type="source" position={Position.Bottom} />
  </div>
}

export function WorkflowNode(props: NodeProps<CardNode>) {
  return <ServiceNode {...props}/>
}

export function ArtifactEdge({id, sourceX, sourceY, targetX, targetY, data}: EdgeProps<PortEdge>) {
  const elbow = data?.bend ?? (sourceY + targetY) / 2
  const path = `M${sourceX} ${sourceY - 3} V${elbow} H${targetX} V${targetY + 3}`
  return <BaseEdge id={id} path={path} className="artifact-edge" interactionWidth={14} />
}

const nodeTypes = {service: ServiceNode, workflow: WorkflowNode}
const edgeTypes = {artifact: ArtifactEdge}

function autoLayout(node: GraphNode, index: number): Point {
  if (node.position) return node.position
  // Rank the graph in columns of up to three nodes. Position data remains outside UMP contracts.
  return {x: 72 + (index % 3) * 218, y: 28 + Math.floor(index / 3) * 106}
}

export default function Graph({model, type = 'service', edit = false, exact = false, onSelect, onMove, onLink}: {
  model: Model; type?: 'service' | 'workflow'; edit?: boolean; exact?: boolean
  onSelect?: (id: string) => void; onMove?: (id: string, point: Point) => void; onLink?: (source: string, target: string) => void
}) {
  const view = useRef<HTMLDivElement>(null)
  const instance = useRef<ReactFlowInstance<CardNode, PortEdge> | null>(null)
  const input = useMemo<CardNode[]>(() => model.nodes.map((node, i) => ({
    id: node.id, type, position: autoLayout(node, i), data: {...node, edit, select: onSelect},
    ariaLabel: node.title, draggable: edit,
  })), [model.nodes, type, edit, onSelect])
  const [nodes, setNodes] = useState(input)
  const edges = useMemo<PortEdge[]>(() => model.edges.map((edge, index) => ({
    id: `${edge.source}-${edge.target}-${index}`, type: 'artifact', source: edge.source, target: edge.target,
    data: {bend: edge.bend, slot: edge.slot}, ariaLabel: edge.slot ?? 'Dependency',
  })), [model.edges])
  useEffect(() => { setNodes(input) }, [input])

  function size() {
    if (!view.current || !instance.current) return
    const width = view.current.clientWidth
    const scale = Math.min(1, width / 748)
    void instance.current.setViewport({x: Math.max(0, (width - 748 * scale) / 2), y: 0, zoom: scale})
  }
  useEffect(() => {
    if (!view.current) return
    const observer = new ResizeObserver(() => size())
    observer.observe(view.current)
    return () => observer.disconnect()
  }, [])

  return <div ref={view} className="graph" aria-label={type === 'workflow' ? 'Workflow graph' : 'Service topology graph'}>
    {nodes.length > 0 ? <ReactFlow<CardNode, PortEdge> nodes={nodes} edges={edges} nodeTypes={nodeTypes} edgeTypes={edgeTypes}
      proOptions={{hideAttribution: true}} onInit={value => {instance.current = value; size()}}
      minZoom={0.35} maxZoom={2} nodesDraggable={edit} nodesConnectable={edit} edgesReconnectable={false}
      zoomOnScroll={false} panOnDrag={!exact || edit} deleteKeyCode={null}
      onConnect={link => { if (link.source && link.target) onLink?.(link.source, link.target) }}
      onNodesChange={changes => setNodes(previous => applyNodeChanges(changes, previous))}
      onNodeClick={(_, node) => onSelect?.(node.id)}
      onNodeDragStop={(_, node) => onMove?.(node.id, node.position)}
      onSelectionChange={edit ? undefined : (value => {if (value.nodes.length === 1) onSelect?.(value.nodes[0].id)})}>
      {!exact && <Controls showInteractive={false}/>}
    </ReactFlow> : <p className="canvas-empty muted">Add a task to start your workflow.</p>}
  </div>
}
