import { useEffect, useState } from 'react'
import type { EventRecord, Session } from './types'

const BASE = '/api/v1/studio'

export class StudioError extends Error {
  constructor(public status: number, message: string) { super(message) }
}

export async function request<T>(path: string, options: {
  method?: string; body?: unknown; csrf?: string; signal?: AbortSignal; approval?: string
} = {}): Promise<T> {
  const headers: Record<string, string> = {Accept: 'application/json'}
  if (options.csrf) headers['X-Studio-CSRF'] = options.csrf
  if (options.approval) headers['X-UMP-Approval-Token'] = options.approval
  if (options.body !== undefined) headers['Content-Type'] = 'application/json'
  const response = await fetch(BASE + path, {method: options.method ?? 'GET', headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    signal: options.signal, credentials: 'same-origin', cache: 'no-store'})
  if (response.status === 204) return undefined as T
  const value = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = value?.detail
    const message = typeof detail === 'string' ? detail :
      detail?.errors?.map((item: {message: string}) => item.message).join('; ') ??
      (response.status >= 500 ? 'A UMP service is temporarily unavailable.' : 'The operation was rejected.')
    throw new StudioError(response.status, message)
  }
  return value as T
}

export function useResource<T>(path: string | null, version = 0) {
  const [result, set] = useState<{data: T | null; error: string; pending: boolean; key: string | null}>({data: null, error: '', pending: true, key: null})
  useEffect(() => {
    if (!path) { set({data: null, error: '', pending: false, key: null}); return }
    const pool = new AbortController()
    set(old => ({data: old.key === path ? old.data : null, error: '', pending: true, key: path}))
    request<T>(path, {signal: pool.signal}).then(data => {
      if (!pool.signal.aborted) set({data, error: '', pending: false, key: path})
    }).catch(error => {
      if (!pool.signal.aborted) set({data: null, error: readable(error), pending: false, key: path})
    })
    return () => pool.abort()
  }, [path, version])
  return result.key === path ? result : {data: null, error: '', pending: Boolean(path)}
}

export function readable(error: unknown) {
  return error instanceof Error ? error.message : 'Studio could not complete the request.'
}

export function getSession() { return request<Session>('/session') }

export function useEvents(enabled: boolean, workflowId?: string, path = '/events') {
  const [records, set] = useState<EventRecord[]>([])
  const [connection, status] = useState<'connecting' | 'live' | 'reconnecting'>('connecting')
  useEffect(() => {
    set([])
    if (!enabled) return
    status('connecting')
    let disposed = false
    let stream: EventSource | null = null
    const suffix = workflowId ? '&workflow_id=' + encodeURIComponent(workflowId) : ''
    const pool = new AbortController()
    function connect(cursor?: number) {
      if (disposed) return
      stream = new EventSource(BASE + path + '?stream=true' + (cursor === undefined ? '' : '&after=' + cursor) + suffix)
      stream.onopen = () => status('live')
      stream.onerror = () => status('reconnecting')
      stream.onmessage = event => {
        const record = JSON.parse(event.data) as EventRecord
        set(previous => previous.some(item => item.message_id === record.message_id)
          ? previous : [record, ...previous].slice(0, 50))
      }
    }
    request<{items: EventRecord[]; next_after: number}>(path + '?' + suffix.slice(1), {signal: pool.signal}).then(snapshot => {
      if (disposed) return
      set(snapshot.items.slice(0, 50))
      connect(snapshot.next_after)
    }).catch(() => connect())
    return () => { disposed = true; pool.abort(); stream?.close() }
  }, [enabled, workflowId, path])
  return {records, connection}
}
