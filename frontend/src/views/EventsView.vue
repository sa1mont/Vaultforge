<script setup lang="ts">
import { computed, ref } from 'vue'
import { useGame } from '../stores/game'
import { useAuth } from '../stores/auth'
import { eventLabels, time, shortId } from '../lib/domain'
import SectionHead from '../components/SectionHead.vue'
import EmptyState from '../components/EmptyState.vue'
const auth=useAuth()
const game=useGame(), type=ref(''), expanded=ref('')
const events=computed(()=>game.events.filter(e=>!type.value||e.event_type===type.value))
</script>
<template>
 <SectionHead eyebrow="SYSTEM / EVENT BUS" title="Журнал событий" description="Transactional Outbox, состояние доставки и live-уведомления."><button class="button ghost" @click="game.refresh()">↻ Синхронизировать</button></SectionHead>
 <div v-if="auth.isAdmin" class="stats-grid">
  <div class="stat"><span class="stat-label">Outbox pending</span><strong>{{game.eventQueue?.pending??'—'}}</strong><small>Ожидают публикации</small></div>
  <div class="stat"><span class="stat-label">Published</span><strong>{{game.eventQueue?.published??'—'}}</strong><small>Успешный Redis PUBLISH</small></div>
  <div class="stat"><span class="stat-label">Craft queue</span><strong>{{game.craftQueue?.pending??'—'}}</strong><small>Незавершённые задания</small></div>
  <div class="stat"><span class="stat-label">Live stream</span><strong class="status-text" :class="game.connection">{{game.connection==='online'?'Online':game.connection==='connecting'?'Connecting':'Offline'}}</strong><small>WebSocket</small></div>
 </div>
 <div class="split-grid wide-left">
  <section class="panel"><div class="panel-head wrap"><h2>История событий</h2><select v-model="type" aria-label="Тип события"><option value="">Все типы</option><option v-for="(label,key) in eventLabels" :key="key" :value="key">{{label}}</option></select></div><p class="muted">Последние 100 записей; фильтр применяется к загруженной истории.</p>
   <article v-for="event in events" :key="event.id" class="event-row"><button class="event-toggle" @click="expanded=expanded===event.id?'':event.id" :aria-expanded="expanded===event.id"><span class="event-dot"></span><span class="record-main"><b>{{eventLabels[event.event_type]||event.event_type}}</b><small class="code">{{event.event_type}} · {{shortId(event.id)}}</small><small>{{time(event.occurred_at)}}</small></span><span class="tag" :class="event.published_at?'completed':'pending'">{{event.published_at?'Published':'Pending'}}</span><span>{{expanded===event.id?'−':'+'}}</span></button><pre v-if="expanded===event.id">{{JSON.stringify(event,null,2)}}</pre></article>
   <EmptyState v-if="!events.length" title="Нет событий" description="Измените инвентарь, совершите покупку или запустите крафт."/>
  </section>
  <section class="panel"><div class="panel-head"><h2>Live feed</h2><span class="status-dot" :class="game.connection"></span></div><p class="muted">Сообщения текущей сессии, не полный журнал.</p><div v-for="event in game.liveEvents" :key="event.id" class="record"><span class="event-dot"></span><div class="record-main"><b>{{eventLabels[event.event_type]||event.event_type}}</b><small>{{time(event.occurred_at)}}</small></div></div><p v-if="!game.liveEvents.length" class="muted">Ожидаем событий…</p></section>
 </div>
</template>
