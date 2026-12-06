<script setup lang="ts">
import { onMounted, onUnmounted, watch } from 'vue'
import { useRoute } from 'vue-router'
import { navigation } from './router'
import { useGame } from './stores/game'
import { useAuth } from './stores/auth'
import LoginView from './views/LoginView.vue'
import EmptyState from './components/EmptyState.vue'
import { LiveSocket } from './lib/socket'
import { time } from './lib/domain'
const game = useGame()
const auth = useAuth()
const route = useRoute()
const stream = new LiveSocket(status => { game.connection = status }, event => game.invalidate(event))
const stopSession = watch(() => auth.user?.id, () => {
  game.resetSession()
  if(auth.user) game.selectPlayer(auth.user.player_id)
  else stream.stop()
})
const stopWatch = watch([()=>auth.user?.id,()=>game.selectedPlayerId], ([account,id])=>{if(account&&id)stream.connect(id);else stream.stop()})
const expire = () => auth.expire()
let poll: ReturnType<typeof setInterval> | undefined
const focusRefresh = () => void game.refresh()
onMounted(() => { void auth.restore(); poll=setInterval(focusRefresh,15000); window.addEventListener('focus',focusRefresh);window.addEventListener('vf-auth-required',expire) })
onUnmounted(() => { stopWatch(); stopSession(); stream.stop(); game.clearTimer(); if(poll)clearInterval(poll); window.removeEventListener('focus',focusRefresh);window.removeEventListener('vf-auth-required',expire) })
function clearWarning() { if (window.confirm('Запрос мог выполниться. Вы проверили актуальное состояние?')) game.clearPending() }
</script>
<template>
  <div v-if="auth.loading" class="login-loader">Проверяем сессию…</div>
  <LoginView v-else-if="!auth.user"/>
  <div v-else class="shell">
    <aside class="sidebar">
      <RouterLink to="/" class="brand"><span class="forge-mark">⟐</span><span>VAULT<span class="gold">FORGE</span><small>ECONOMY ENGINE</small></span></RouterLink>
      <div class="nav-caption">ИГРОВОЙ КАБИНЕТ</div>
      <nav aria-label="Разделы">
        <RouterLink v-for="n in navigation.filter(n=>auth.isAdmin||n.path!=='/setup')" :key="n.path" :to="n.path" class="nav-link" active-class="active" exact-active-class="active"><span class="nav-icon">{{ n.icon }}</span><span>{{n.title}}</span></RouterLink>
      </nav>
      <div class="sidebar-foot"><span class="status-dot" :class="game.connection"></span><span>Vaultforge<br/><small>v1.0.0 · {{auth.user.role}}</small></span></div>
    </aside>
    <div class="workspace">
      <header class="topbar">
        <div class="page-path"><span>VAULTFORGE</span><span class="muted">/</span><strong>{{route.meta.title}}</strong></div>
        <div class="header-controls">
          <span class="connection" :class="game.connection"><span class="status-dot" :class="game.connection"></span>{{game.connection==='online'?'Live':game.connection==='connecting'?'Подключение':'Офлайн'}}</span>
          <button class="button ghost refresh" :disabled="game.loading" @click="game.refresh()">↻ <span>Обновить</span></button>
          <label class="player-select"><span class="avatar">{{game.player?.username.charAt(0).toUpperCase() || '?'}}</span>
            <select :disabled="game.busy||!auth.isAdmin" aria-label="Выбор игрока" :value="game.selectedPlayerId || ''" @change="game.selectPlayer(($event.target as HTMLSelectElement).value || null)">
              <option value="" disabled>Выберите игрока</option><option v-for="p in game.players" :key="p.id" :value="p.id">{{p.username}}</option>
            </select>
          </label>
          <span class="auth-role">{{auth.user.role}}</span><button class="button ghost small" :disabled="auth.busy||game.busy" @click="auth.signOut()">Выйти</button>
        </div>
      </header>
      <main>
        <div v-if="auth.error" class="alert error">{{auth.error}}</div>
        <div v-if="game.error" class="alert error" role="alert"><b>Не удалось загрузить данные</b><span>{{game.error}}</span> <button class="button small" @click="game.refresh()">Повторить</button></div>
        <div v-if="game.mutationError" class="alert error" role="alert">{{game.mutationError}}<button class="text-button" aria-label="Закрыть сообщение" @click="game.mutationError=''">×</button></div>
        <div v-if="game.pendingCommand" class="alert warning"><div><strong>Неизвестный результат запроса</strong><div class="muted code">{{game.pendingCommand.path}}</div></div><div class="actions"><button class="button primary" :disabled="game.busy" @click="game.retryPending()">Повторить с тем же ключом</button><button class="button ghost" :disabled="game.busy" @click="clearWarning">Снять предупреждение</button></div></div>
        <div v-if="game.notice" class="alert success" role="status">{{game.notice}}<button class="text-button" aria-label="Закрыть сообщение" @click="game.notice=''">×</button></div>
        <div v-if="game.loading && !game.updatedAt" class="loading-banner"><span class="spinner"></span>Загрузка состояния из PostgreSQL…</div>
        <EmptyState v-if="route.path==='/setup'&&!auth.isAdmin" title="Доступ ограничен" description="Подготовка данных доступна администраторам." to="/" action="Вернуться на обзор"/>
        <RouterView v-else :key="game.selectedPlayerId || 'none'"/>
        <footer class="page-foot"><span>Vaultforge · {{auth.user.username}}</span><span>Синхронизация: {{time(game.updatedAt)}}</span></footer>
      </main>
    </div>
  </div>
</template>
