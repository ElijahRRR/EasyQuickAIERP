<!-- 登录。账号由管理员建，没有注册；忘了密码也找管理员 -->
<template>
  <div class="flex w-full h-screen">
    <LoginLeftView />
    <div class="relative flex-1">
      <div class="auth-right-wrap">
        <div class="form">
          <h3 class="title">登录</h3>
          <ElForm class="fields" label-position="top" size="large" @submit.prevent="submit">
            <ElFormItem label="邮箱">
              <ElInput v-model="email" name="email" autocomplete="username" autofocus />
            </ElFormItem>
            <ElFormItem label="密码" :error="wrong">
              <ElInput
                v-model="password"
                name="password"
                type="password"
                autocomplete="current-password"
                show-password
              />
            </ElFormItem>
            <ElButton
              class="go"
              type="primary"
              native-type="submit"
              :loading="busy"
              :disabled="!email.trim() || !password"
              >登录</ElButton
            >
            <p>没有账号，或者忘了密码，找团队管理员。</p>
          </ElForm>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
  import { signIn } from '@/api/auth'
  import { useUserStore } from '@/store/modules/user'
  import { readError } from '@/utils/http/error'

  defineOptions({ name: 'Login' })
  const router = useRouter()
  const route = useRoute()
  const email = ref('')
  const password = ref('')
  const wrong = ref('')
  const busy = ref(false)
  watch([email, password], () => (wrong.value = ''))

  const submit = async () => {
    if (busy.value || !email.value.trim() || !password.value) return
    busy.value = true
    try {
      await signIn(email.value.trim(), password.value)
      useUserStore().setLoginStatus(true)
      const back = String(route.query.redirect ?? '')
      // 只回站内的页面
      await router.push(/^\/[^/\\]/.test(back) ? back : '/')
    } catch (e) {
      wrong.value = e instanceof Error ? e.message : readError(e).message
    } finally {
      busy.value = false
    }
  }
</script>

<style scoped>
  @import './style.css';

  .fields {
    margin-top: 28px;
  }
  .go {
    width: 100%;
    margin-top: 8px;
  }
  /* 出错的一行离输入框远一点，不贴着边 */
  :deep(.el-form-item__error) {
    padding-top: 4px;
    line-height: 1.2;
  }
  p {
    margin-top: 16px;
    font-size: var(--text-sub);
    color: var(--muted);
  }
</style>
