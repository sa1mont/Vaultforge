<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useGame } from '../stores/game'
import { fmt, integer, inventoryName, statusNames, time } from '../lib/domain'
import SectionHead from '../components/SectionHead.vue'
import ItemIcon from '../components/ItemIcon.vue'
import EmptyState from '../components/EmptyState.vue'
const game=useGame()
const mode=ref<'all'|'mine'>('all'), search=ref(''), selected=ref(''), showSell=ref(false)
const sourceId=ref(''), sourceSlot=ref(-1), sellerWallet=ref(''), sellQuantity=ref(1), price=ref(1)
const buyerBag=ref(''), buyerWallet=ref(''), buyQuantity=ref(1), returnBag=ref('')
const list=computed(()=>(mode.value==='all'?game.listings:game.ownListings).filter(l=>[game.itemName(l.item_template_id),l.currency_code,game.playerName(l.seller_player_id)].some(v=>v.toLowerCase().includes(search.value.toLowerCase()))))
const listing=computed(()=>[...game.listings,...game.ownListings].find(l=>l.id===selected.value))
const own=computed(()=>listing.value?.seller_player_id===game.selectedPlayerId)
const source=computed(()=>game.inventories.find(i=>i.id===sourceId.value))
const stack=computed(()=>source.value?.slots.find(s=>s.slot_index===sourceSlot.value))
const eligible=computed(()=>game.wallets.filter(w=>w.currency_code===listing.value?.currency_code))
const buyerBalance=computed(()=>eligible.value.find(w=>w.id===buyerWallet.value)?.balance ?? 0)
const canSell=computed(()=>!!stack.value && game.wallets.some(w=>w.id===sellerWallet.value) && integer(sellQuantity.value,1,stack.value.quantity) && integer(price.value,1,1e12) && sellQuantity.value*price.value<=1e12)
const canBuy=computed(()=>!!listing.value && !own.value && listing.value.status==='active' && integer(buyQuantity.value,1,listing.value.remaining_quantity) && game.inventories.some(i=>i.id===buyerBag.value) && eligible.value.some(w=>w.id===buyerWallet.value) && buyQuantity.value*listing.value.price_per_unit<=buyerBalance.value)
watch(()=>game.inventories.map(i=>i.id),ids=>{for(const field of [sourceId,buyerBag,returnBag])if(!ids.includes(field.value))field.value=ids[0]||''},{immediate:true})
watch(()=>game.wallets.map(w=>w.id),ids=>{if(!ids.includes(sellerWallet.value))sellerWallet.value=ids[0]||''},{immediate:true})
watch(sourceId,()=>{sourceSlot.value=-1;sellQuantity.value=1})
watch(()=>eligible.value.map(w=>w.id),ids=>{if(!ids.includes(buyerWallet.value))buyerWallet.value=ids[0]||''},{immediate:true})
watch(selected,()=>{buyQuantity.value=1;returnBag.value=game.inventories.find(i=>i.id===listing.value?.source_inventory_id)?.id||game.inventories[0]?.id||''})
async function sell(){if(!canSell.value)return;const result=await game.mutate('/marketplace/listings',{source_inventory_id:sourceId.value,source_slot:sourceSlot.value,seller_wallet_id:sellerWallet.value,quantity:sellQuantity.value,price_per_unit:price.value},true);if(result){showSell.value=false;mode.value='mine'}}
async function buy(){if(!canBuy.value||!listing.value)return;await game.mutate('/marketplace/listings/'+listing.value.id+'/buy',{buyer_inventory_id:buyerBag.value,buyer_wallet_id:buyerWallet.value,quantity:buyQuantity.value},true)}
async function cancel(){if(!listing.value||!own.value||listing.value.status!=='active'||!returnBag.value)return;if(!window.confirm('Отменить лот и вернуть непроданные предметы?'))return;await game.mutate('/marketplace/listings/'+listing.value.id+'/cancel',{return_inventory_id:returnBag.value},true)}
</script>
<template>
 <SectionHead eyebrow="TRADE / MARKETPLACE" title="Торговая площадка" description="Покупайте ресурсы у других игроков или выставляйте собственные предложения."><button class="button primary" :disabled="!game.player||!game.wallets.length" @click="showSell=!showSell">{{showSell?'Закрыть форму':'+ Выставить лот'}}</button></SectionHead>
 <section v-if="showSell" class="panel form-panel">
  <div class="panel-head"><h2>Новое предложение</h2><span class="chip">Резервирование предметов</span></div>
  <form class="form-grid" @submit.prevent="sell">
   <label>Источник<select v-model="sourceId"><option v-for="inv in game.inventories" :key="inv.id" :value="inv.id">{{inventoryName(inv.kind)}}</option></select></label>
   <label>Предмет<select v-model.number="sourceSlot"><option :value="-1">Выберите стопку</option><option v-for="s in source?.slots||[]" :key="s.id" :value="s.slot_index">{{s.name}} ×{{s.quantity}} · слот {{s.slot_index+1}}</option></select></label>
   <label>Кошелёк продавца<select v-model="sellerWallet"><option v-for="w in game.wallets" :key="w.id" :value="w.id">{{w.currency_code}}</option></select></label>
   <label>Количество<input v-model.number="sellQuantity" type="number" min="1" :max="stack?.quantity||1" required/></label>
   <label>Цена за единицу<input v-model.number="price" type="number" min="1" max="1000000000000" required/></label>
   <div class="form-submit"><span class="muted">Всего {{fmt(sellQuantity*price)}}</span><button class="button primary" :disabled="!canSell||game.busy">Выставить</button></div>
  </form>
 </section>
 <div class="toolbar"><div class="tabs"><button class="tab" :class="{selected:mode==='all'}" @click="mode='all'">Все предложения <span class="chip">{{game.listings.length}}</span></button><button class="tab" :class="{selected:mode==='mine'}" @click="mode='mine'">Мои лоты</button></div><input v-model="search" class="search" type="search" placeholder="Поиск предмета или валюты" aria-label="Поиск лотов"/></div>
 <div class="split-grid wide-left">
  <section class="panel"><div class="panel-head"><h2>{{mode==='all'?'Активные лоты':'История моих лотов'}}</h2><small>{{list.length}} предложений</small></div>
   <div v-if="list.length" class="market-items"><button v-for="l in list" :key="l.id" class="market-row" :class="{selected:l.id===selected}" @click="selected=l.id"><ItemIcon :name="game.itemName(l.item_template_id)" :rarity="game.itemMap.get(l.item_template_id)?.rarity" :code="game.itemMap.get(l.item_template_id)?.code"/><span class="record-main"><b>{{game.itemName(l.item_template_id)}}</b><small>{{game.playerName(l.seller_player_id)}} · {{l.remaining_quantity}} из {{l.initial_quantity}} шт.</small></span><span class="market-price"><b class="gold">{{fmt(l.price_per_unit)}} {{l.currency_code}}</b><small>за шт. · {{statusNames[l.status]}}</small></span></button></div>
   <EmptyState v-else title="Нет предложений" description="Пока рынок пуст или фильтр не нашёл подходящие лоты."/>
  </section>
  <section class="panel detail-panel">
   <template v-if="listing">
    <div class="item-detail"><ItemIcon size="lg" :name="game.itemName(listing.item_template_id)" :rarity="game.itemMap.get(listing.item_template_id)?.rarity"/><div><span class="tag" :class="listing.status">{{statusNames[listing.status]}}</span><h2>{{game.itemName(listing.item_template_id)}}</h2></div></div>
    <div class="meta-row"><span>Продавец</span><b>{{game.playerName(listing.seller_player_id)}}</b></div><div class="meta-row"><span>В наличии</span><b>{{listing.remaining_quantity}} шт.</b></div><div class="meta-row"><span>Цена за шт.</span><b class="gold">{{fmt(listing.price_per_unit)}} {{listing.currency_code}}</b></div>
    <form v-if="listing.status==='active'&&own" class="form" @submit.prevent="cancel"><label>Вернуть в<select v-model="returnBag"><option v-for="inv in game.inventories" :key="inv.id" :value="inv.id">{{inventoryName(inv.kind)}}</option></select></label><button class="button danger" :disabled="game.busy||!returnBag">Отменить лот</button></form>
    <form v-else-if="listing.status==='active'&&game.player" class="form" @submit.prevent="buy">
     <label>Получить в<select v-model="buyerBag"><option v-for="inv in game.inventories" :key="inv.id" :value="inv.id">{{inventoryName(inv.kind)}}</option></select></label>
     <label>Оплатить кошельком<select v-model="buyerWallet"><option value="">Нет подходящего кошелька</option><option v-for="w in eligible" :key="w.id" :value="w.id">{{w.currency_code}} · {{fmt(w.balance)}}</option></select></label>
     <label>Количество<input v-model.number="buyQuantity" required type="number" min="1" :max="listing.remaining_quantity"/></label>
     <div class="invoice"><span>К оплате</span><strong>{{fmt(buyQuantity*listing.price_per_unit)}} {{listing.currency_code}}</strong></div>
     <button class="button primary" :disabled="game.busy||!canBuy">Купить</button><small v-if="buyQuantity*listing.price_per_unit>buyerBalance" class="error-text">Недостаточно средств</small>
    </form>
    <small class="muted">Создан {{time(listing.created_at)}}</small>
   </template>
   <EmptyState v-else title="Выберите лот" description="Просмотрите цену, доступное количество и условия покупки."/>
  </section>
 </div>
</template>
