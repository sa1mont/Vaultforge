<script setup lang="ts">
import { computed } from 'vue'
import type { Rarity } from '../api/types'
const props=defineProps<{name:string; rarity?:Rarity; code?:string; icon?:unknown; size?:'sm'|'lg'}>()
const glyph=computed(()=>{
 if(typeof props.icon==='string' && props.icon.length<=8) return props.icon
 const code=(props.code || props.name).toLowerCase()
 if(/ingot|metal|слиток/.test(code))return '▰'
 if(/ore|руда|stone|камень/.test(code))return '◆'
 if(/coal|уголь/.test(code))return '◈'
 if(/wood|дерево/.test(code))return '▥'
 if(/potion|зелье/.test(code))return '⚗'
 if(/sword|меч/.test(code))return '⚔'
 return props.name.slice(0,1).toUpperCase()
})
</script>
<template><span class="item-icon" :class="[rarity || 'common',size || '']" aria-hidden="true">{{glyph}}</span></template>
