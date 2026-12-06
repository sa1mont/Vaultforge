import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { ApiFailure, get, post } from '../api/client'

export interface Account { id:string; username:string; player_id:string; role:'player'|'admin' }
export const useAuth = defineStore('auth', () => {
  const user = ref<Account|null>(null), loading=ref(true), busy=ref(false), error=ref('')
  const isAdmin=computed(()=>user.value?.role==='admin')
  let epoch=0
  async function restore(){
    const rev=++epoch
    loading.value=true
    try{const value=await get<Account>('/auth/me');if(rev===epoch)user.value=value}
    catch(e){if(rev===epoch){user.value=null;if(!(e instanceof ApiFailure && e.status===401))error.value=e instanceof Error?e.message:'Ошибка авторизации'}}
    finally{if(rev===epoch)loading.value=false}
  }
  async function signIn(username:string,password:string,register=false){
    if(busy.value)return
    const rev=++epoch;busy.value=true;error.value=''
    try{
      if(register)await post('/auth/register',{username,password})
      const value=await post<Account>('/auth/login',{username,password})
      if(rev===epoch)user.value=value
    }catch(e){if(rev===epoch)error.value=e instanceof Error?e.message:'Ошибка входа'}
    finally{if(rev===epoch){busy.value=false;loading.value=false}}
  }
  async function signOut(){
    if(busy.value)return
    busy.value=true;error.value=''
    try{await post('/auth/logout',{});expire()}
    catch(e){if(e instanceof ApiFailure&&e.status===401)expire();else error.value='Выход не подтверждён: '+(e instanceof Error?e.message:'Ошибка сети')}
    finally{busy.value=false}
  }
  function expire(){++epoch;user.value=null;busy.value=false;loading.value=false}
  return {user,loading,busy,error,isAdmin,restore,signIn,signOut,expire}
})
