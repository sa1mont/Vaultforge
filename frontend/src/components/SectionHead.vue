<script setup lang="ts">defineProps<{eyebrow?:string; title:string; description:string}>()</script>
<template><div class="section-head"><div><div class="eyebrow">{{eyebrow || 'VAULTFORGE / CONTROL PANEL'}}</div><h1>{{title}}</h1><p>{{description}}</p></div><div class="section-actions"><slot/></div></div></template>
