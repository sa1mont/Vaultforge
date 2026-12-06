<script setup lang="ts">defineProps<{title:string; description:string; to?:string; action?:string}>()</script>
<template><div class="empty"><div class="empty-icon">◇</div><h3>{{title}}</h3><p>{{description}}</p><RouterLink v-if="to" :to="to" class="button primary">{{action || 'Перейти'}}</RouterLink></div></template>
