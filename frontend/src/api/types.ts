export type UUID = string
export type Rarity = 'common' | 'rare' | 'epic' | 'legendary'
export interface Player { id: UUID; username: string; created_at: string; inventory: {id: UUID; kind: string; capacity: number} }
export interface Item { id: UUID; code: string; name: string; rarity: Rarity; max_stack: number; attributes: Record<string, unknown> }
export interface InventorySummary { id: UUID; player_id: UUID; kind: string; capacity: number }
export interface Stack { id: UUID; slot_index: number; item_template_id: UUID; code: string; name: string; rarity: Rarity; max_stack: number; quantity: number }
export interface Inventory extends InventorySummary { used_slots: number; slots: Stack[] }
export interface Currency { code: string; name: string }
export interface Wallet { id: UUID; player_id: UUID; currency_code: string; balance: number; version: number }
export interface LedgerEntry { id: UUID; transaction_id: UUID; wallet_id: UUID; wallet_version: number; currency_code: string; delta: number; balance_after: number; kind: string; created_at: string }
export interface Listing {
  id: UUID; seller_player_id: UUID; seller_wallet_id: UUID; source_inventory_id: UUID; item_template_id: UUID
  currency_code: string; initial_quantity: number; remaining_quantity: number; price_per_unit: number
  status: 'active' | 'sold' | 'cancelled'; created_at: string
}
export interface Material { item_template_id: UUID; quantity: number }
export interface Recipe { id: UUID; code: string; name: string; duration_seconds: number; inputs: Material[]; outputs: Material[]; created_at: string }
export interface Job {
  id: UUID; player_id: UUID; recipe_id: UUID; source_inventory_id: UUID; output_inventory_id: UUID
  settled_inventory_id: UUID | null; batch_size: number; duration_seconds: number
  status: 'pending' | 'completed' | 'cancelled'; started_at: string; ready_at: string; finished_at: string | null
  inputs: Material[]; outputs: Material[]; next_attempt_at: string | null; auto_attempts: number; last_auto_error: string | null
}
export interface DomainEvent {
  id: UUID; schema_version: 1; event_type: string; aggregate_type: string; aggregate_id: UUID
  player_ids: UUID[]; payload: Record<string, unknown>; occurred_at: string
}
export interface EventRecord extends DomainEvent { published_at: string | null; attempt_count: number; next_attempt_at: string | null; last_error: string | null }
export interface CraftQueue { pending: number; waiting: number; due: number; leased: number; retry_waiting: number }
export interface EventQueue { pending: number; due: number; leased: number; retry_waiting: number; published: number }
export type Payload = Record<string, unknown>

export interface DirectoryEntry { id: UUID; username: string }
export interface RecipientWallet { id: UUID; currency_code: string }
