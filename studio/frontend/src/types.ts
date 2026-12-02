import type {InstanceReference} from './instance'

export type StatusTone = 'healthy' | 'pending' | 'info' | 'error' | 'muted'
export type Mode = 'demo' | 'operate'
export type Session = {
  actor: string
  owner: string
  role: 'developer' | 'approver' | 'viewer'
  csrf: string
  features: { factory: boolean; cognitive: boolean; adaptive: boolean; federation?: boolean; infrastructure?: boolean }
}
export type EventRecord = {
  sequence: number
  message_id: string
  type: string
  source: string
  at: string
  task_id?: string
  workflow_id?: string
  request_id?: string
  correlation_id?: string
}
export type Point = { x: number; y: number }
export type GraphNode = {
  id: string; title: string; caption: string; position?: Point; status?: string; instance_id?: InstanceReference["instance_id"]
}
export type GraphEdge = { source: string; target: string; slot?: string; bend?: number }
export type Graph = { nodes: GraphNode[]; edges: GraphEdge[] }
export type Task = {
  task_id: string
  capability: string
  target_service?: string
  service_version?: string
  dependencies: Record<string, string>
  payload: Record<string, unknown>
  timeout_seconds: number
  max_attempts: number
}
export type Definition = { workflow_id: string; correlation_id: string; timeout_seconds: number; tasks: Task[] }
export type Draft = { draft_id: string; revision: number; title: string; definition: Definition; layout: Record<string, Point> }
export type Manifest = {
  service_id: string; version: string; capability: string; image_digest?: string;
  manifest: { input_schema: string; output_schema: string; dependencies: Record<string, string>; idempotency: string }
}
export type Reference = {
  artifact_id: string; execution_id: string; workflow_id: string; task_id: string;
  checksum_sha256: string; output_schema: string; size_bytes: number; expires_at: string;
}
export type Execution = {
  workflow_id: string; status: string; correlation_id: string; definition_tasks: Task[]; layout: Draft['layout']
  tasks: Record<string, {state: string; attempt: number; artifact: Reference | null; error: {code: string} | null}>
}
export type Page<T> = { items: T[]; next_offset: number | null }
export type FactoryItem = { id: string; capability: string; version: string; state: string; deadline: string; workflow_id?: string }
export type FactoryRequest = FactoryItem & {
  candidate?: {digest: string; specification: {
    manifest?: {service_id: string; service_version: string}
    artifact_access?: string
    request?: {required_permissions?: string[]; security_constraints?: {network?: string}}
  }}
  build?: {image_digest: string; config_digest?: string}
  validation?: {passed: boolean; image_digest: string; report: {checks?: string[]; security?: {status?: string; native_vulnerability_db?: string}}}
  approval?: {granted: boolean}
  deployment?: {state: string; manifest?: {service_id: string; service_version: string}}
}
