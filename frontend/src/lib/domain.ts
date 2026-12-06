import type { Inventory, Material, Recipe, DomainEvent, Payload } from '../api/types'

export const fmt = (number: number) => Intl.NumberFormat('ru-RU').format(number)
export const time = (value: string | null | undefined) => value ? new Date(value).toLocaleString('ru-RU') : '—'
export const shortId = (value: string) => value.slice(0, 8)
export const inventoryName = (kind: string) => kind === 'bag' ? 'Сумка' : kind === 'warehouse' ? 'Хранилище' : kind
export const rarityNames: Record<string, string> = {common: 'Обычный', rare: 'Редкий', epic: 'Эпический', legendary: 'Легендарный'}
export const statusNames: Record<string, string> = {active:'Активен', sold:'Продан', cancelled:'Отменён', pending:'В работе', completed:'Завершён'}
export function integer(value: unknown, min = 1, max = Number.MAX_SAFE_INTEGER): boolean {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= min && value <= max
}
export function slotItems(inventory: Inventory | undefined) {
  if (!inventory) return []
  const byIndex = new Map(inventory.slots.map(slot => [slot.slot_index, slot]))
  return Array.from({length: inventory.capacity}, (_, index) => ({index, stack: byIndex.get(index)}))
}
export function materialTotal(inventory: Inventory | undefined, itemId: string): number {
  return inventory?.slots.filter(slot => slot.item_template_id === itemId).reduce((sum, slot) => sum + slot.quantity, 0) ?? 0
}
export function craftRequirements(recipe: Recipe | undefined, batch: number, inventory: Inventory | undefined) {
  if (!recipe || !integer(batch, 1, 100)) return []
  return recipe.inputs.map(m => ({...m, required: m.quantity * batch, available: materialTotal(inventory, m.item_template_id)}))
}
export function craftAllowed(recipe: Recipe | undefined, batch: number, inventory: Inventory | undefined): boolean {
  if (!recipe || !inventory || !integer(batch, 1, 100) || recipe.duration_seconds * batch > 86400) return false
  if ([...recipe.inputs, ...recipe.outputs].some(m => m.quantity * batch > 1000000)) return false
  return craftRequirements(recipe, batch, inventory).every(m => m.available >= m.required)
}
export function remainingSeconds(readyAt: string, now: number) { return Math.max(0, Math.ceil((Date.parse(readyAt) - now) / 1000)) }
export function duration(seconds: number) {
  if (seconds >= 3600) return Math.floor(seconds / 3600) + ' ч ' + Math.floor(seconds % 3600 / 60) + ' мин'
  return seconds >= 60 ? Math.floor(seconds / 60) + ' мин ' + seconds % 60 + ' с' : seconds + ' с'
}
export function commandPayload(body: Payload, key: string): Payload { return {...body, idempotency_key: key} }
export function websocketUrl(origin: string, playerId: string | null) {
  const url = new URL('/api/v1/events/ws', origin)
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
  if (playerId) url.searchParams.set('player_id', playerId)
  return url.toString()
}
export function isDomainEvent(v: unknown): v is DomainEvent {
  if (!v || typeof v !== 'object') return false
  const e = v as Partial<DomainEvent>
  return e.schema_version === 1 && typeof e.id === 'string' && typeof e.event_type === 'string'
    && typeof e.aggregate_id === 'string' && typeof e.aggregate_type === 'string' && typeof e.occurred_at === 'string'
    && Array.isArray(e.player_ids) && e.player_ids.every(id => typeof id === 'string')
    && !!e.payload && typeof e.payload === 'object' && !Array.isArray(e.payload)
}
export const eventLabels: Record<string,string> = {
  'player.created':'Создан игрок', 'inventory.created':'Создан инвентарь', 'inventory.changed':'Инвентарь изменён',
  'economy.wallet_created':'Создан кошелёк', 'economy.transaction':'Денежная операция',
  'marketplace.listed':'Выставлен лот', 'marketplace.purchased':'Покупка', 'marketplace.cancelled':'Отмена лота',
  'crafting.started':'Крафт запущен', 'crafting.completed':'Крафт завершён', 'crafting.cancelled':'Крафт отменён',
}
export function validMaterials(rows: Material[]) {
  return rows.length >= 1 && rows.length <= 20 && new Set(rows.map(m => m.item_template_id)).size === rows.length
    && rows.every(m => !!m.item_template_id && integer(m.quantity, 1, 100000))
}
export class RecentIds {
  private seen = new Set<string>()
  private capacity: number
  constructor(capacity = 2048) { this.capacity = capacity }
  remember(id: string) {
    if (this.seen.has(id)) return false
    this.seen.add(id)
    if (this.seen.size > this.capacity) {
      const first = this.seen.values().next().value
      if (first !== undefined) this.seen.delete(first)
    }
    return true
  }
}
