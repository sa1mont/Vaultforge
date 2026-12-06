import { isDomainEvent, RecentIds, websocketUrl } from './domain'
import type { DomainEvent } from '../api/types'
export type SocketStatus = 'connecting' | 'online' | 'offline'
export class LiveSocket {
  private ws: WebSocket | null = null
  private retry: ReturnType<typeof setTimeout> | null = null
  private watchdog: ReturnType<typeof setInterval> | null = null
  private revision = 0
  private delay = 1000
  private recent = new RecentIds()
  constructor(
    private onStatus: (status: SocketStatus) => void,
    private onInvalidate: (event?: DomainEvent) => void,
  ) {}
  connect(playerId: string | null) {
    this.stop()
    const generation = ++this.revision
    this.delay = 1000
    this.recent = new RecentIds()
    const open = () => {
      if (generation !== this.revision) return
      this.onStatus('connecting')
      let ws: WebSocket
      try { ws = new WebSocket(websocketUrl(window.location.origin, playerId)) }
      catch { schedule(); return }
      this.ws = ws
      let lastSeen = Date.now()
      this.watchdog = setInterval(() => {
        if (generation === this.revision && Date.now() - lastSeen > 40000) ws.close()
      }, 5000)
      ws.onmessage = ({data}) => {
        if (generation !== this.revision || typeof data !== 'string') return
        lastSeen = Date.now()
        try {
          const message = JSON.parse(data)
          if (message.type === 'ready') {
            this.delay = 1000; this.onStatus('online'); this.onInvalidate()
          } else if (message.type === 'resync_required') this.onInvalidate()
          else if (message.type === 'event' && isDomainEvent(message.event) && this.recent.remember(message.event.id)) {
            this.onInvalidate(message.event)
          }
        } catch { /* invalid data is not state */ }
      }
      ws.onerror = () => ws.close()
      ws.onclose = () => {
        if (generation !== this.revision) return
        this.ws = null
        if (this.watchdog !== null) clearInterval(this.watchdog)
        this.watchdog = null
        schedule()
      }
    }
    const schedule = () => {
      if (generation !== this.revision) return
      this.onStatus('offline')
      const wait = this.delay
      this.delay = Math.min(30000, this.delay * 2)
      this.retry = setTimeout(open, wait)
    }
    open()
  }
  stop() {
    ++this.revision
    if (this.retry !== null) clearTimeout(this.retry)
    if (this.watchdog !== null) clearInterval(this.watchdog)
    this.retry = this.watchdog = null
    if (this.ws) { this.ws.onclose = null; this.ws.onerror = null; this.ws.onmessage = null; this.ws.close(); this.ws = null }
    this.onStatus('offline')
  }
}
