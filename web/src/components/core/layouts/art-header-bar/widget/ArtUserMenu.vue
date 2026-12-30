<!-- 右上角的账号：是谁、哪个团队、退出登录 -->
<template>
  <ElPopover
    placement="bottom-end"
    :width="220"
    :hide-after="0"
    :offset="10"
    trigger="click"
    :show-arrow="false"
  >
    <template #reference>
      <button type="button" class="mr-5 c-p max-sm:mr-4" aria-label="账号">
        <ElAvatar :size="32">{{ me?.name.slice(0, 1) }}</ElAvatar>
      </button>
    </template>
    <b>{{ me?.name }}</b>
    <p>{{ role }}</p>
    <ElButton class="out" @click="leave">退出登录</ElButton>
  </ElPopover>
</template>

<script setup lang="ts">
  import { signOut } from '@/api/auth'
  import { useUserStore } from '@/store/modules/user'

  defineOptions({ name: 'ArtUserMenu' })
  const user = useUserStore()
  const { me } = storeToRefs(user)
  const role = computed(() =>
    me.value?.superuser
      ? '超级用户，能看全部团队'
      : `${me.value?.teams[0]?.name ?? '还没有团队'}，${me.value?.role === 'admin' ? '管理员' : '成员'}`
  )
  const leave = async () => {
    await signOut()
    user.logOut()
  }
</script>

<style scoped>
  .el-avatar {
    font-size: var(--text-main);
    font-weight: 500;
    color: var(--primary);
    background: var(--primary-soft);
  }
  b {
    font-size: var(--text-block);
    color: var(--title);
  }
  p {
    font-size: var(--text-sub);
    color: var(--muted);
  }
  .out {
    width: 100%;
    margin-top: 12px;
  }
</style>
