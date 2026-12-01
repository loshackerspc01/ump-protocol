// The fixtures correspond to the three Figma review states and are only used in /demo.
import type { Graph, EventRecord } from './types'

export const navigation = [
  ['overview', 'Overview'], ['ai', 'AI Workspace'], ['topology', 'System Topology'],
  ['services', 'Microservices'], ['workflows', 'Workflows'], ['factory', 'Dynamic Factory'],
  ['deployments', 'Deployments'], ['artifacts', 'Artifacts'], ['memory', 'Memory & Knowledge'],
  ['adaptive', 'Adaptive Intelligence'], ['approvals', 'Approvals'], ['observability', 'Observability'],
  ['security', 'Security & Audit'], ['settings', 'Settings'],
] as const

export const overviewGraph: Graph = {
  nodes: [
    {id: 'cognitive', title: 'Cognitive Core', caption: 'AI consumer', position: {x: 297, y: 19}},
    {id: 'runtime', title: 'UMP Runtime', caption: 'orchestration', position: {x: 297, y: 125}},
    {id: 'registry', title: 'Registry', caption: 'discovery', position: {x: 83, y: 261}},
    {id: 'nats', title: 'NATS JetStream', caption: 'event transport', position: {x: 297, y: 261}},
    {id: 'factory', title: 'Factory', caption: 'provisioning', position: {x: 511, y: 261}},
  ],
  edges: [
    {source: 'cognitive', target: 'runtime'},
    ...['registry', 'nats', 'factory'].map(target => ({source: 'runtime', target, bend: 229})),
  ],
}
export const workflowGraph: Graph = {
  nodes: [
    {id: 'extract', title: 'Extractor', caption: 'document.extract', position: {x: 297, y: 19}},
    {id: 'classify', title: 'Classifier', caption: 'data.classify', position: {x: 83, y: 164}},
    {id: 'analyze', title: 'Analyzer', caption: 'statistics.analyze', position: {x: 511, y: 164}},
    {id: 'report', title: 'Report Generator', caption: 'report.generate', position: {x: 297, y: 301}},
  ],
  edges: [
    {source: 'extract', target: 'classify', bend: 129}, {source: 'extract', target: 'analyze', bend: 129},
    {source: 'classify', target: 'report', bend: 271}, {source: 'analyze', target: 'report', bend: 271},
  ],
}
export const demoEvents: EventRecord[] = [
  {sequence: 1, message_id: 'demo-1', type: 'task.completed', source: 'Extractor', at: '04:15:01'},
  {sequence: 2, message_id: 'demo-2', type: 'artifact.created', source: 'Artifact A-032', at: '04:15:02'},
  {sequence: 3, message_id: 'demo-3', type: 'capability.requested', source: 'statistics.analyze', at: '04:15:03'},
]
export const lifecycle = [
  'Discover alternatives', 'Generate specification', 'Generate candidate source',
  'Build OCI image', 'Independent validation', 'Security scan & SBOM',
  'Human approval', 'Deploy isolated container', 'Register capability',
]
