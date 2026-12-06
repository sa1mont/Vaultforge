<script setup lang="ts">
import { computed, ref, watch, onMounted, onUnmounted } from 'vue'
import { useGame } from '../stores/game'
import { useAuth } from '../stores/auth'
import { craftAllowed, craftRequirements, duration, inventoryName, fmt, remainingSeconds, statusNames, time } from '../lib/domain'
import type { Job } from '../api/types'
import SectionHead from '../components/SectionHead.vue'
import ItemIcon from '../components/ItemIcon.vue'
import EmptyState from '../components/EmptyState.vue'
const auth=useAuth()
const game=useGame()
const recipeId=ref(''), sourceId=ref(''), outputId=ref(''), batch=ref(1), showHistory=ref(false), finishBag=ref(''), now=ref(Date.now())
let timer: ReturnType<typeof setInterval>|undefined
onMounted(()=>{timer=setInterval(()=>now.value=Date.now(),1000)})
onUnmounted(()=>{if(timer)clearInterval(timer)})
const recipe=computed(()=>game.recipes.find(r=>r.id===recipeId.value))
const source=computed(()=>game.inventories.find(i=>i.id===sourceId.value))
const requirements=computed(()=>craftRequirements(recipe.value,batch.value,source.value))
const canStart=computed(()=>craftAllowed(recipe.value,batch.value,source.value)&&game.inventories.some(i=>i.id===outputId.value))
const jobs=computed(()=>game.jobs.filter(j=>showHistory.value||j.status==='pending').slice().sort((a,b)=>b.started_at.localeCompare(a.started_at)))
watch(()=>game.recipes.map(r=>r.id),ids=>{if(!ids.includes(recipeId.value))recipeId.value=ids[0]||''},{immediate:true})
watch(()=>game.inventories.map(i=>i.id),ids=>{for(const r of [sourceId,outputId])if(!ids.includes(r.value))r.value=ids[0]||'';if(finishBag.value&&!ids.includes(finishBag.value))finishBag.value=''},{immediate:true})
async function start(){if(!canStart.value||!recipe.value)return;await game.mutate('/crafting/jobs',{recipe_id:recipe.value.id,source_inventory_id:sourceId.value,output_inventory_id:outputId.value,batch_size:batch.value},true)}
async function settle(job:Job,action:'complete'|'cancel'){
 if(job.status!=='pending')return
 if(action==='cancel'&&!window.confirm('Отменить производство и вернуть ингредиенты?'))return
 await game.mutate('/crafting/jobs/'+job.id+'/'+action,{...(finishBag.value?{inventory_id:finishBag.value}:{})},true)
}
function progress(job:Job){return job.status==='completed'?100:job.status==='cancelled'?0:Math.min(100,Math.max(0,100*(now.value-Date.parse(job.started_at))/(job.duration_seconds*1000)))}
</script>
<template>
 <SectionHead eyebrow="PRODUCTION / WORKSHOP" title="Мастерская" description="Рецепты, пакетное производство и автоматически выполняемые задания."><RouterLink v-if="auth.isAdmin" to="/setup" class="button ghost">+ Создать рецепт</RouterLink></SectionHead>
 <div class="split-grid wide-left">
  <section class="panel"><div class="panel-head"><h2>Рецепты</h2><span class="chip">{{game.recipes.length}} доступно</span></div>
   <EmptyState v-if="!game.recipes.length" title="Нет рецептов" description="Создайте шаблоны ингредиентов и рецепт в разделе подготовки." :to="auth.isAdmin?'/setup':undefined" action="Настроить"/>
   <template v-else>
    <div class="recipe-list"><button v-for="r in game.recipes" :key="r.id" class="recipe-button" :class="{selected:recipeId===r.id}" @click="recipeId=r.id"><span>⚒</span><span class="record-main"><b>{{r.name}}</b><small>{{duration(r.duration_seconds)}} / цикл</small></span><span>›</span></button></div>
    <div v-if="recipe" class="recipe-preview"><h3>{{recipe.name}}</h3><div class="ingredients"><div v-for="m in requirements" :key="m.item_template_id" class="ingredient"><ItemIcon :name="game.itemName(m.item_template_id)" :rarity="game.itemMap.get(m.item_template_id)?.rarity"/><div class="record-main"><b>{{game.itemName(m.item_template_id)}}</b><small :class="m.available>=m.required?'positive':'negative'">{{fmt(m.available)}} / {{fmt(m.required)}}</small></div></div></div><div class="transform-arrow">↓ Результат</div>
     <div class="ingredients"><div v-for="m in recipe.outputs" :key="m.item_template_id" class="ingredient"><ItemIcon :name="game.itemName(m.item_template_id)" :rarity="game.itemMap.get(m.item_template_id)?.rarity"/><div class="record-main"><b>{{game.itemName(m.item_template_id)}}</b><small>× {{fmt(m.quantity*batch)}}</small></div></div></div>
    </div>
   </template>
  </section>
  <section class="panel"><h2>Настройки производства</h2><form class="form" @submit.prevent="start">
   <label>Списать ресурсы из<select v-model="sourceId"><option v-for="i in game.inventories" :key="i.id" :value="i.id">{{inventoryName(i.kind)}}</option></select></label>
   <label>Выдать результат в<select v-model="outputId"><option v-for="i in game.inventories" :key="i.id" :value="i.id">{{inventoryName(i.kind)}}</option></select></label>
   <label>Количество циклов<input v-model.number="batch" type="number" min="1" max="100" required/></label><div class="invoice"><span>Длительность</span><strong>{{recipe?duration(recipe.duration_seconds*batch):'—'}}</strong></div><button class="button primary" :disabled="!canStart||game.busy">⚒ Запустить крафт</button>
   <small v-if="!canStart" class="muted">Проверьте наличие ресурсов, рецепт, инвентари и лимит партии.</small>
  </form></section>
 </div>
 <section class="panel"><div class="panel-head wrap"><h2>Задания <span class="chip">{{game.jobs.filter(j=>j.status==='pending').length}} активных</span></h2><div class="actions"><label class="check"><input v-model="showHistory" type="checkbox"/>Показывать историю</label></div></div>
  <label class="inline-label">Ручная выдача / возврат в<select v-model="finishBag"><option value="">Инвентарь задания (по умолчанию)</option><option v-for="i in game.inventories" :key="i.id" :value="i.id">{{inventoryName(i.kind)}}</option></select></label>
  <div v-if="!jobs.length" class="empty compact"><h3>Нет заданий</h3><p>Запусти изготовление первого предмета.</p></div>
  <article v-for="job in jobs" :key="job.id" class="job">
    <div class="job-top"><span class="job-glyph">⚒</span><div class="record-main"><b>{{game.recipes.find(r=>r.id===job.recipe_id)?.name||job.recipe_id.slice(0,8)}} ×{{job.batch_size}}</b><small>{{game.bagName(job.output_inventory_id)}} · {{time(job.started_at)}}</small></div><span class="tag" :class="job.status">{{statusNames[job.status]}}</span></div>
    <div v-if="job.status==='pending'" class="job-progress"><div class="progress"><span :style="{width:progress(job)+'%'}"></span></div><span class="muted">{{remainingSeconds(job.ready_at,now)>0?duration(remainingSeconds(job.ready_at,now)):'Готово к выдаче — ожидает worker'}}</span></div>
    <small v-if="job.last_auto_error" class="error-text">{{job.last_auto_error}} · повтор {{time(job.next_attempt_at)}}</small>
    <div v-if="job.status==='pending'" class="actions"><button class="button small" :disabled="game.busy||remainingSeconds(job.ready_at,now)>0" @click="settle(job,'complete')">Получить вручную</button><button class="button small danger" :disabled="game.busy" @click="settle(job,'cancel')">Отменить</button></div>
    <small v-else class="muted">Завершено: {{time(job.finished_at)}}</small>
  </article>
 </section>
</template>
