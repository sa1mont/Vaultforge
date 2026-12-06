import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { ApiFailure, get, getAll, post } from '../api/client'
import type { DirectoryEntry, Player, Item, InventorySummary, Inventory, Currency, Wallet, Listing, Recipe, Job, EventRecord, CraftQueue, EventQueue, Payload, DomainEvent } from '../api/types'
import { commandPayload, inventoryName, shortId } from '../lib/domain'
import { useAuth } from './auth'
import type { SocketStatus } from '../lib/socket'

interface PendingCommand { path: string; body: Payload; playerId: string | null }
export const useGame = defineStore('game', () => {
  const auth = useAuth()
  const directory = ref<DirectoryEntry[]>([])
  const players = ref<Player[]>([]), items = ref<Item[]>([]), currencies = ref<Currency[]>([]), recipes = ref<Recipe[]>([])
  const inventories = ref<Inventory[]>([]), wallets = ref<Wallet[]>([]), listings = ref<Listing[]>([]), ownListings = ref<Listing[]>([])
  const jobs = ref<Job[]>([]), events = ref<EventRecord[]>([]), liveEvents = ref<DomainEvent[]>([])
  const craftQueue = ref<CraftQueue | null>(null), eventQueue = ref<EventQueue | null>(null)
  const selectedPlayerId = ref<string | null>(null)
  const player = computed(() => players.value.find(p => p.id === selectedPlayerId.value))
  const itemMap = computed(() => new Map(items.value.map(item => [item.id,item])))
  const loading = ref(false), busy = ref(false), error = ref(''), notice = ref(''), mutationError = ref('')
  const connection = ref<SocketStatus>('offline'), pendingCommand = ref<PendingCommand | null>(null)
  const updatedAt = ref<string | null>(null)
  let commandEpoch = 0
  let generation = 0, queued = false, active: Promise<void> | null = null
  let debounce: ReturnType<typeof setTimeout> | null = null

  function setSelection(id: string | null) {
    if (selectedPlayerId.value === id) return
    selectedPlayerId.value = id; ++generation
    inventories.value = []; wallets.value = []; ownListings.value = []; jobs.value = []; events.value = []; liveEvents.value = []
  }
  function selectPlayer(id: string | null) {
    if (!auth.user || (!auth.isAdmin && id!==auth.user.player_id)) return
    setSelection(id); void refresh()
  }
  function resetSession() {
    ++generation; ++commandEpoch; queued=false; clearTimer()
    selectedPlayerId.value=null; directory.value=[]; players.value=[]; items.value=[]; currencies.value=[]; recipes.value=[]
    inventories.value=[]; wallets.value=[]; listings.value=[]; ownListings.value=[]; jobs.value=[]; events.value=[]; liveEvents.value=[]
    craftQueue.value=null; eventQueue.value=null; updatedAt.value=null; pendingCommand.value=null
    error.value=''; notice.value=''; mutationError.value=''; busy.value=false
  }
  async function load() {
    loading.value = true
    try {
      while (queued) {
        queued = false
        const rev = generation, id = selectedPlayerId.value
        if (!auth.user) continue
        const admin = auth.isAdmin
        try {
          const [p, d, i, c, r, l, cq, eq] = await Promise.all([
            getAll<Player>('/players'), getAll<DirectoryEntry>('/players/directory'), getAll<Item>('/items'), getAll<Currency>('/economy/currencies'),
            getAll<Recipe>('/crafting/recipes'), getAll<Listing>('/marketplace/listings', {status:'active'}),
            admin ? get<CraftQueue>('/crafting/queue') : Promise.resolve(null), admin ? get<EventQueue>('/events/queue') : Promise.resolve(null),
          ])
          if (rev !== generation) continue
          players.value = p; directory.value=d
          if (!id || !p.some(x => x.id === id)) {
            const next = p[0]?.id ?? null
            if (next !== id) { setSelection(next); queued = true; continue }
          }
          const [inv, ws, own, js, ev] = id ? await Promise.all([
            get<InventorySummary[]>('/inventories', {player_id:id}).then(rows => Promise.all(rows.map(v => get<Inventory>('/inventories/'+v.id)))),
            get<Wallet[]>('/economy/wallets', {player_id:id}),
            getAll<Listing>('/marketplace/listings', {seller_player_id:id}),
            getAll<Job>('/crafting/jobs', {player_id:id}),
            get<EventRecord[]>('/events', {player_id:id, limit:100}),
          ]) : [[], [], [], [], await get<EventRecord[]>('/events', {limit:100})] as [Inventory[], Wallet[], Listing[], Job[], EventRecord[]]
          if (rev !== generation) continue
          items.value=i; currencies.value=c; recipes.value=r; listings.value=l; craftQueue.value=cq; eventQueue.value=eq
          inventories.value=inv; wallets.value=ws; ownListings.value=own; jobs.value=js; events.value=ev
          error.value=''; updatedAt.value=new Date().toISOString()
        } catch (e) {
          if (rev === generation) error.value = e instanceof Error ? e.message : 'Не удалось обновить данные'
        }
      }
    } finally { loading.value=false; active=null }
  }
  function refresh(): Promise<void> {
    if (!auth.user) return Promise.resolve()
    queued=true
    if (!active) active=load()
    return active
  }
  function invalidate(event?: DomainEvent) {
    if (event) liveEvents.value = [event, ...liveEvents.value.filter(x => x.id !== event.id)].slice(0, 50)
    if (debounce !== null) clearTimeout(debounce)
    debounce=setTimeout(() => { debounce=null; void refresh() }, 220)
  }
  function clearTimer() { if (debounce !== null) clearTimeout(debounce); debounce=null }

  async function execute<T>(path: string, body: Payload, idempotent: boolean, playerId: string | null): Promise<T | null> {
    if (busy.value || !auth.user) return null
    const rev=++commandEpoch
    busy.value=true; notice.value=''; mutationError.value=''
    try {
      const result = await post<T>(path, body)
      if (rev!==commandEpoch) return null
      pendingCommand.value=null
      notice.value='Операция выполнена. Запрошено обновление данных.'
      await refresh()
      return result
    } catch (e) {
      if (rev!==commandEpoch) return null
      mutationError.value = e instanceof Error ? e.message : 'Ошибка операции'
      if (e instanceof ApiFailure && e.uncertain) {
        if (idempotent) {
          pendingCommand.value={path,body,playerId}
          mutationError.value += ' Результат неизвестен. Повторите тот же запрос с исходным ключом.'
        } else mutationError.value += ' Результат неизвестен — проверьте данные перед повтором.'
      } else pendingCommand.value=null
      await refresh()
      return null
    } finally { if (rev===commandEpoch) busy.value=false }
  }
  function mutate<T = unknown>(path: string, body: Payload, idempotent = false): Promise<T | null> {
    if (pendingCommand.value) {
      mutationError.value='Сначала разберите предыдущую операцию с неизвестным результатом.'
      return Promise.resolve(null)
    }
    return execute<T>(path, idempotent ? commandPayload(body, crypto.randomUUID()) : body, idempotent, selectedPlayerId.value)
  }
  function retryPending() {
    const command=pendingCommand.value
    if (command) return execute(command.path, command.body, true, command.playerId)
  }
  function clearPending() {
    pendingCommand.value=null
    mutationError.value='Предупреждение снято. Перед новой операцией сверьте состояние.'
  }
  function itemName(id: string) { return itemMap.value.get(id)?.name ?? shortId(id) }
  function playerName(id: string) { return directory.value.find(p=>p.id===id)?.username ?? shortId(id) }
  function bagName(id: string) { const inv=inventories.value.find(x=>x.id===id); return inv?inventoryName(inv.kind):shortId(id) }
  return {directory,resetSession,players,items,currencies,recipes,inventories,wallets,listings,ownListings,jobs,events,liveEvents,craftQueue,eventQueue,selectedPlayerId,player,itemMap,loading,busy,error,notice,mutationError,connection,pendingCommand,updatedAt,selectPlayer,refresh,invalidate,clearTimer,mutate,retryPending,clearPending,itemName,playerName,bagName}
})
