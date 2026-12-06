import { createRouter, createWebHistory } from 'vue-router'
import DashboardView from './views/DashboardView.vue'
import InventoryView from './views/InventoryView.vue'
import WalletView from './views/WalletView.vue'
import MarketView from './views/MarketView.vue'
import CraftingView from './views/CraftingView.vue'
import EventsView from './views/EventsView.vue'
import SetupView from './views/SetupView.vue'

export const navigation = [
  {path:'/', title:'Обзор', icon:'◈', component:DashboardView},
  {path:'/inventory', title:'Инвентарь', icon:'▦', component:InventoryView},
  {path:'/wallets', title:'Кошельки', icon:'◉', component:WalletView},
  {path:'/marketplace', title:'Торговая площадка', icon:'⇄', component:MarketView},
  {path:'/crafting', title:'Мастерская', icon:'⚒', component:CraftingView},
  {path:'/events', title:'Журнал событий', icon:'⌁', component:EventsView},
  {path:'/setup', title:'Подготовка данных', icon:'⚙', component:SetupView},
]
export default createRouter({
  history: createWebHistory(),
  routes:[...navigation.map(({path, title,component})=>({path,component,meta:{title}})), {path:'/:pathMatch(.*)*',redirect:'/'}],
})
