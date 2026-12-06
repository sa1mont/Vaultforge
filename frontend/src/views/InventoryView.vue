<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useGame } from '../stores/game'
import { useAuth } from '../stores/auth'
import { fmt, inventoryName, rarityNames, slotItems, integer } from '../lib/domain'
import SectionHead from '../components/SectionHead.vue'
import ItemIcon from '../components/ItemIcon.vue'
import EmptyState from '../components/EmptyState.vue'
const auth=useAuth()
const game=useGame()
const selectedId=ref(''), slot=ref<number|null>(null), targetId=ref(''), targetSlot=ref(-1), amount=ref(1)
const inventory=computed(()=>game.inventories.find(i=>i.id===selectedId.value))
const stack=computed(()=>inventory.value?.slots.find(s=>s.slot_index===slot.value))
const target=computed(()=>game.inventories.find(i=>i.id===targetId.value))
watch(()=>game.inventories.map(i=>i.id),ids=>{if(!ids.includes(selectedId.value))selectedId.value=ids[0]||'';if(!ids.includes(targetId.value))targetId.value=ids[0]||''},{immediate:true})
watch(selectedId,()=>{slot.value=null; targetId.value=selectedId.value; targetSlot.value=-1})
watch(targetId,()=>targetSlot.value=-1)
watch(slot,()=>amount.value=1)
const canMove=computed(()=>!!stack.value && !!target.value && integer(amount.value,1,stack.value.quantity) && integer(targetSlot.value,0,target.value.capacity-1) && !(targetId.value===selectedId.value&&targetSlot.value===slot.value))
async function createWarehouse(){if(game.selectedPlayerId)await game.mutate('/inventories',{player_id:game.selectedPlayerId,kind:'warehouse',capacity:100})}
async function move(){if(!canMove.value||!stack.value)return; await game.mutate('/inventories/'+selectedId.value+'/move',{source_slot:stack.value.slot_index,target_inventory_id:targetId.value,target_slot:targetSlot.value,quantity:amount.value})}
async function remove(){if(!stack.value||!integer(amount.value,1,stack.value.quantity))return;if(!window.confirm('Списать выбранное количество безвозвратно?'))return;await game.mutate('/inventories/'+selectedId.value+'/remove',{slot_index:stack.value.slot_index,quantity:amount.value})}
</script>
<template>
 <SectionHead eyebrow="ASSETS / STORAGE" title="Инвентарь" description="Выберите слот, просмотрите предмет или переместите стопку."><RouterLink v-if="auth.isAdmin" to="/setup" class="button ghost">+ Выдать ресурсы</RouterLink><button v-else-if="game.player&&!game.inventories.some(i=>i.kind==='warehouse')" class="button ghost" :disabled="game.busy" @click="createWarehouse">+ Склад (100 слотов)</button></SectionHead>
 <EmptyState v-if="!inventory" title="Нет инвентаря" description="Выберите или создайте игрока." :to="auth.isAdmin?'/setup':undefined" action="Подготовка"/>
 <template v-else>
  <div class="tabs"><button v-for="inv in game.inventories" :key="inv.id" class="tab" :class="{selected:selectedId===inv.id}" @click="selectedId=inv.id">{{inventoryName(inv.kind)}} <span class="chip">{{inv.used_slots}}/{{inv.capacity}}</span></button></div>
  <div class="inventory-layout">
   <section class="panel inventory-panel">
    <div class="panel-head"><div><h2>{{inventoryName(inventory.kind)}}</h2><small class="muted">{{inventory.used_slots}} из {{inventory.capacity}} слотов</small></div><span class="chip">UUID {{inventory.id.slice(0,8)}}</span></div>
    <div class="progress"><span :style="{width:(inventory.used_slots/inventory.capacity*100)+'%'}"></span></div>
    <div class="slot-grid">
     <button v-for="entry in slotItems(inventory)" :key="entry.index" class="slot" :class="[entry.stack?.rarity || 'vacant',{selected:slot===entry.index}]" :aria-label="entry.stack ? 'Слот '+entry.index+': '+entry.stack.name+' ×'+entry.stack.quantity : 'Пустой слот '+entry.index" @click="slot=entry.index">
      <span class="slot-number">{{entry.index+1}}</span>
      <ItemIcon v-if="entry.stack" :name="entry.stack.name" :code="entry.stack.code" :rarity="entry.stack.rarity" :icon="game.itemMap.get(entry.stack.item_template_id)?.attributes.icon"/>
      <span v-else class="slot-empty">+</span><small v-if="entry.stack" class="slot-count">{{fmt(entry.stack.quantity)}}</small>
     </button>
    </div>
    <div class="rarity-legend"><span v-for="(name,key) in rarityNames" :key="key" :class="'rarity-text '+key">● {{name}}</span></div>
   </section>
   <section class="panel detail-panel">
    <template v-if="stack">
     <div class="item-detail"><ItemIcon size="lg" :name="stack.name" :rarity="stack.rarity" :code="stack.code"/><div><div :class="'rarity-text '+stack.rarity">{{rarityNames[stack.rarity]}}</div><h2>{{stack.name}}</h2><span class="muted">{{fmt(stack.quantity)}} / {{fmt(stack.max_stack)}} шт.</span></div></div>
     <div class="meta-row"><span>Слот</span><b>{{stack.slot_index+1}}</b></div><div class="meta-row"><span>Код</span><b class="code">{{stack.code}}</b></div>
     <form class="form" @submit.prevent="move">
      <h3>Перемещение</h3><label>Количество<input v-model.number="amount" type="number" min="1" :max="stack.quantity" required/></label>
      <label>Инвентарь назначения<select v-model="targetId"><option v-for="inv in game.inventories" :key="inv.id" :value="inv.id">{{inventoryName(inv.kind)}}</option></select></label>
      <label>Слот назначения<select v-model.number="targetSlot"><option :value="-1" disabled>Выберите слот</option><option v-for="s in slotItems(target)" :key="s.index" :value="s.index">{{s.index+1}} — {{s.stack?.name || 'Пусто'}}</option></select></label>
      <button class="button primary" :disabled="!canMove || game.busy">Переместить</button>
     </form><button class="button danger stretch" :disabled="game.busy || !integer(amount,1,stack.quantity)" @click="remove">Списать {{amount}} шт.</button>
    </template>
    <EmptyState v-else :title="slot===null?'Выберите слот':'Пустой слот'" description="Выберите предмет, чтобы увидеть его параметры и доступные действия."/>
   </section>
  </div>
 </template>
</template>
