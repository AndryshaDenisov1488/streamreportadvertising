import { useEffect, useRef, useState } from 'react'

import { getAccessToken, tryRefreshAccessToken } from '@/api/client'

const apiBase = import.meta.env.VITE_API_BASE ?? '/api/v1'

export const useStreamWs = (
  streamId: string | undefined,
  onEvent: (msg: Record<string, unknown>) => void,
  enabled = true,
) => {
  const cb = useRef(onEvent)
  cb.current = onEvent
  const [disconnected, setDisconnected] = useState(false)

  useEffect(() => {
    if (!streamId || !enabled) {
      return
    }
    setDisconnected(false)
    const proto = window.location.protocol === 'https:' ? 'wss' : 'ws'
    const url = `${proto}://${window.location.host}${apiBase}/ws/stream-events/${streamId}`
    let active = true
    let socket: WebSocket | undefined
    let timer: ReturnType<typeof setTimeout> | undefined
    let failures = 0
    const connect = () => {
      if (!active) return
      const ws = new WebSocket(url)
      socket = ws
      ws.onopen = () => {
        const token = getAccessToken()
        if (!token || !active) {
          ws.close(4001)
          return
        }
        ws.send(JSON.stringify({ type: 'auth', access_token: token }))
      }
      ws.onmessage = (ev) => {
        if (!active) return
        let data: Record<string, unknown>
        try {
          data = JSON.parse(ev.data as string) as Record<string, unknown>
        } catch {
          return
        }
        // Presence is sent only after the backend has accepted this subscription.
        if (failures > 0) {
          failures = 0
          setDisconnected(false)
          cb.current({ type: 'resync' })
        }
        cb.current(data)
      }
      ws.onclose = async ({ code }) => {
        if (!active) return
        setDisconnected(true)
        const retryMs = Math.min(30_000, 1000 * 2 ** failures++)
        if (code === 4401 || code === 4001) await tryRefreshAccessToken()
        if (active) timer = setTimeout(connect, retryMs)
      }
    }
    connect()
    return () => {
      active = false
      clearTimeout(timer)
      socket?.close()
    }
  }, [streamId, enabled])
  return enabled && disconnected
}
