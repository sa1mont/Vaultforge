<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useGame } from '../stores/game'
import { useAuth } from '../stores/auth'
import { get } from '../api/client'
import type { LedgerEntry, RecipientWallet } from '../api/types'
import { integer, fmt, time, shortId } from '../lib/domain'
import SectionHead from '../components/SectionHead.vue'
import EmptyState from '../components/EmptyState.vue'
const auth=useAuth()
const game=useGame(), walletId=ref(''), targetPlayer=ref(''), targetWallet=ref(''), amount=ref(1)
const currencyCode=ref('')
const availableCurrencies=computed(()=>game.currencies.filter(c=>!game.wallets.some(w=>w.currency_code===c.code)))
async function createOwnWallet(){if(currencyCode.value&&game.selectedPlayerId)await game.mutate('/economy/wallets',{player_id:game.selectedPlayerId,currency_code:currencyCode.value})}
const wallet=computed(()=>game.wallets.find(w=>w.id===walletId.value))
const ledger=ref<LedgerEntry[]>([]), ledgerError=ref(''), ledgerLoading=ref(false), targetWallets=ref<(RecipientWallet & {player_id:string})[]>([]), targetError=ref('')
let ledgerGeneration=0,targetGeneration=0
watch(()=>game.wallets.map(w=>w.id),ids=>{if(!ids.includes(walletId.value))walletId.value=ids[0]||''},{immediate:true})
watch([walletId,()=>game.updatedAt],async()=>{
 const revision=++ledgerGeneration,id=walletId.value;ledgerError.value='';ledger.value=[];if(!id){ledger.value=[];return}
 ledgerLoading.value=true
 try{const rows=await get<LedgerEntry[]>('/economy/wallets/'+id+'/ledger',{limit:100});if(revision===ledgerGeneration)ledger.value=rows}
 catch(e){if(revision===ledgerGeneration){ledger.value=[];ledgerError.value=e instanceof Error?e.message:'Ошибка журнала'}}
 finally{if(revision===ledgerGeneration)ledgerLoading.value=false}
},{immediate:true})
watch([targetPlayer,()=>wallet.value?.currency_code,()=>game.updatedAt],async()=>{
 const revision=++targetGeneration;targetError.value='';const player=targetPlayer.value;const code=wallet.value?.currency_code
 if(!player||!code){targetWallets.value=[];targetWallet.value='';return}
 try{const rows=(await get<RecipientWallet[]>('/economy/recipients',{player_id:player})).filter(w=>w.currency_code===code).map(w=>({...w,player_id:player}));if(revision===targetGeneration){targetWallets.value=rows;if(!rows.some(w=>w.id===targetWallet.value))targetWallet.value=rows[0]?.id||''}}
 catch(e){if(revision===targetGeneration){targetWallets.value=[];targetWallet.value='';targetError.value=e instanceof Error?e.message:'Ошибка'}} 
},{immediate:true})
async function transfer(){if(!wallet.value||!targetWallet.value||!targetWallets.value.some(w=>w.id===targetWallet.value && w.player_id===targetPlayer.value && w.currency_code===wallet.value?.currency_code)||!integer(amount.value,1,wallet.value.balance))return;await game.mutate('/economy/transfer',{source_wallet_id:wallet.value.id,target_wallet_id:targetWallet.value,amount:amount.value},true)}
</script>
<template>
 <SectionHead eyebrow="ECONOMY / DOUBLE ENTRY" title="Кошельки" description="Баланс, переводы и неизменяемый журнал проводок."><RouterLink v-if="auth.isAdmin" class="button ghost" to="/setup">+ Создать кошелёк</RouterLink></SectionHead>
 <section v-if="availableCurrencies.length" class="panel"><h2>Открыть кошелёк</h2><form class="form" @submit.prevent="createOwnWallet"><label>Валюта<select v-model="currencyCode"><option value="">Выберите валюту</option><option v-for="c in availableCurrencies" :key="c.code" :value="c.code">{{c.name}}</option></select></label><button class="button primary" :disabled="game.busy||!currencyCode||!game.selectedPlayerId">Создать кошелёк</button></form></section>
 <EmptyState v-if="!wallet" title="Нет кошельков" description="Создайте валюту и кошелёк выбранного игрока." :to="auth.isAdmin?'/setup':undefined" action="Подготовка"/>
 <template v-else>
  <div class="wallet-grid"><button v-for="w in game.wallets" :key="w.id" class="wallet-card" :class="{selected:walletId===w.id}" @click="walletId=w.id"><div class="wallet-top"><span class="coin">◉</span><span class="chip">{{w.currency_code.toUpperCase()}}</span></div><span class="muted">{{game.currencies.find(c=>c.code===w.currency_code)?.name||w.currency_code}}</span><strong>{{fmt(w.balance)}}</strong><small>Версия {{w.version}}</small></button></div>
  <div class="split-grid wide-left">
   <section class="panel"><div class="panel-head"><h2>Журнал проводок</h2><span class="chip">Последние 100</span></div>
    <p v-if="ledgerError" class="error-text">{{ledgerError}}</p><p v-else-if="ledgerLoading" class="muted">Загрузка…</p>
    <div v-if="ledger.length" class="table-wrap"><table><thead><tr><th>Операция</th><th>Изменение</th><th>Остаток</th><th>Время</th></tr></thead><tbody><tr v-for="e in ledger" :key="e.id"><td><b>{{e.kind}}</b><small class="code">{{shortId(e.transaction_id)}}</small></td><td :class="e.delta>0?'positive':'negative'">{{e.delta>0?'+':''}}{{fmt(e.delta)}}</td><td>{{fmt(e.balance_after)}}</td><td class="muted">{{time(e.created_at)}}</td></tr></tbody></table></div>
    <p v-else-if="!ledgerLoading" class="muted">Нет проводок.</p>
   </section>
   <section class="panel"><h2>Перевод</h2><p class="muted">Доступно {{fmt(wallet.balance)}} {{wallet.currency_code}}</p>
    <form class="form" @submit.prevent="transfer"><label>Получатель<select v-model="targetPlayer"><option value="">Выберите игрока</option><option v-for="p in game.directory.filter(p=>p.id!==game.selectedPlayerId)" :key="p.id" :value="p.id">{{p.username}}</option></select></label>
     <label>Кошелёк получателя<select v-model="targetWallet"><option value="">Нет выбранного кошелька</option><option v-for="w in targetWallets" :key="w.id" :value="w.id">{{w.currency_code}} · {{shortId(w.id)}}</option></select></label><small v-if="targetError" class="error-text">{{targetError}}</small>
     <label>Сумма<input v-model.number="amount" type="number" min="1" :max="wallet.balance" required/></label>
     <button class="button primary" :disabled="game.busy || !targetWallets.some(w=>w.id===targetWallet&&w.player_id===targetPlayer&&w.currency_code===wallet?.currency_code) || !integer(amount,1,wallet.balance)">Перевести</button>
    </form>
   </section>
  </div>
 </template>
</template>
