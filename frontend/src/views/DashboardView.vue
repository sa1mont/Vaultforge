<script setup lang="ts">
import { computed } from 'vue'
import { useGame } from '../stores/game'
import { useAuth } from '../stores/auth'
import { fmt, eventLabels, time } from '../lib/domain'
import ItemIcon from '../components/ItemIcon.vue'
import SectionHead from '../components/SectionHead.vue'
import EmptyState from '../components/EmptyState.vue'
const auth=useAuth()
const game=useGame()
const slots=computed(()=>game.inventories.reduce((sum,i)=>sum+i.used_slots,0))
const capacity=computed(()=>game.inventories.reduce((sum,i)=>sum+i.capacity,0))
const count=computed(()=>game.inventories.reduce((sum,i)=>sum+i.slots.reduce((s,slot)=>s+slot.quantity,0),0))
const pending=computed(()=>game.jobs.filter(j=>j.status==='pending').length)
</script>
<template>
  <SectionHead eyebrow="ОБЗОР / COMMAND CENTER" :title="game.player ? 'Добро пожаловать, '+game.player.username : 'Кузница готова'" description="Управляйте ресурсами, валютой и производством в одном пространстве."><RouterLink v-if="auth.isAdmin" to="/setup" class="button ghost">⚙ Подготовка данных</RouterLink></SectionHead>
  <EmptyState v-if="!game.player" title="Нет выбранного игрока" description="Создайте первый профиль или выберите существующий в верхней панели." :to="auth.isAdmin?'/setup':undefined" action="Создать игрока"/>
  <template v-else>
    <div class="hero-banner"><div><span class="eyebrow gold">YOUR ECONOMY / LIVE STATE</span><h2>Кузница {{game.player.username}}</h2><p>Все показатели получены из API. Управляйте активами и наблюдайте за движением ресурсов.</p><RouterLink class="button primary" to="/inventory">Открыть инвентарь →</RouterLink></div><div class="hero-decoration" aria-hidden="true">⟐</div></div>
    <div class="stats-grid">
      <div class="stat"><span class="stat-label">Предметы</span><strong>{{fmt(count)}}</strong><small>Всего единиц в инвентарях</small></div>
      <div class="stat"><span class="stat-label">Занятые слоты</span><strong>{{slots}}<span class="muted"> / {{capacity}}</span></strong><div class="progress"><span :style="{width:(capacity?slots/capacity*100:0)+'%'}"></span></div></div>
      <div class="stat"><span class="stat-label">Крафт</span><strong>{{pending}}</strong><small>Незавершённых заданий</small></div>
      <div class="stat"><span class="stat-label">Мои лоты</span><strong>{{game.ownListings.filter(l=>l.status==='active').length}}</strong><small>Активные предложения</small></div>
    </div>
    <div class="split-grid">
      <section class="panel"><div class="panel-head"><h2>Кошельки</h2><RouterLink to="/wallets" class="link">Все →</RouterLink></div>
        <div v-if="!game.wallets.length" class="muted">Нет кошельков. <RouterLink to="/wallets">Создать</RouterLink></div>
        <div v-for="w in game.wallets" :key="w.id" class="record"><span class="coin">◉</span><div class="record-main"><b>{{game.currencies.find(c=>c.code===w.currency_code)?.name || w.currency_code}}</b><small>{{w.currency_code.toUpperCase()}}</small></div><strong class="gold">{{fmt(w.balance)}}</strong></div>
      </section>
      <section class="panel"><div class="panel-head"><h2>Содержимое инвентарей</h2><RouterLink to="/inventory" class="link">Инвентарь →</RouterLink></div>
        <div class="compact-inventory"><div v-for="s in game.inventories.flatMap(i=>i.slots).slice(0,8)" :key="s.id" class="mini-item"><ItemIcon :name="s.name" :rarity="s.rarity" :code="s.code"/><div class="record-main"><b>{{s.name}}</b><small>{{fmt(s.quantity)}} шт.</small></div></div></div>
        <p v-if="!count" class="muted">Сумки пока пусты.</p>
      </section>
    </div>
  </template>
  <section class="panel"><div class="panel-head"><h2>Последние события</h2><RouterLink to="/events" class="link">Журнал →</RouterLink></div>
    <div v-for="e in game.events.slice(0,6)" :key="e.id" class="record"><span class="event-dot"></span><div class="record-main"><b>{{eventLabels[e.event_type] || e.event_type}}</b><small class="code">{{e.event_type}}</small></div><small>{{time(e.occurred_at)}}</small></div>
    <p v-if="!game.events.length" class="muted">Событий пока нет.</p>
  </section>
</template>
