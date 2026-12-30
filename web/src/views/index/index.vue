<!-- 布局容器 -->
<template>
  <div class="app-layout">
    <aside id="app-sidebar">
      <ArtSidebarMenu />
    </aside>

    <main id="app-main">
      <div id="app-header">
        <ArtHeaderBar />
      </div>
      <div id="app-content">
        <ArtPageContent />
      </div>
    </main>

    <div id="app-global">
      <ArtGlobalComponent />
    </div>
  </div>
</template>

<script setup lang="ts">
  import { useTodoBadge } from '@/hooks/core/useTodoBadge'

  defineOptions({ name: 'AppLayout' })
  useTodoBadge()
</script>

<style lang="scss" scoped>
  @use './style';
</style>
