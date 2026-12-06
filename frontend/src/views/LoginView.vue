<script setup lang="ts">
import { ref } from 'vue'
import { useAuth } from '../stores/auth'
const auth=useAuth()
const username=ref(''), password=ref(''), register=ref(false)
async function submit(){await auth.signIn(username.value,password.value,register.value);password.value=''}
</script>
<template>
 <div class="login-shell">
  <div class="login-card">
   <div class="brand"><span class="forge-mark">⟐</span><span>VAULT<span class="gold">FORGE</span><small>ECONOMY ENGINE · v1.0</small></span></div>
   <div class="eyebrow">ГИЛЬДЕЙСКАЯ СИСТЕМА / ACCOUNT</div>
   <h1>{{register?'Создать учётную запись':'Вход в кузницу'}}</h1>
   <p class="muted">Управляйте своим инвентарём, валютой и производством.</p>
   <div v-if="auth.error" class="alert error" role="alert">{{auth.error}}</div>
   <form class="form" @submit.prevent="submit">
    <label>Имя пользователя<input v-model.trim="username" required pattern="[a-z0-9_]{3,32}" minlength="3" maxlength="32" autocomplete="username"/></label>
    <label>Пароль<input v-model="password" required type="password" minlength="12" maxlength="128" :autocomplete="register?'new-password':'current-password'"/></label>
    <button class="button primary" :disabled="auth.busy">{{auth.busy?'Подождите…':register?'Зарегистрироваться':'Войти'}}</button>
   </form>
   <button class="button ghost stretch" :disabled="auth.busy" @click="register=!register;auth.error=''">{{register?'Уже есть аккаунт — войти':'Создать новый аккаунт'}}</button>
   <p class="login-foot">Старые игровые профили привязывает администратор. Регистрация не присваивает существующие ресурсы.</p>
  </div>
 </div>
</template>
