<template>
  <div id="app">
    <el-container>
      <el-aside v-if="!isMobile" :width="isCollapse ? '64px' : '200px'">
        <div class="sidebar">
          <div class="logo">
            <img v-show="isCollapse" src="/vite.svg" alt="Logo" class="logo-img">
            <h2 v-show="!isCollapse">自媒体发布系统</h2>
          </div>
          <el-menu
            :router="true"
            :default-active="activeMenu"
            :collapse="isCollapse"
            class="sidebar-menu"
            background-color="#001529"
            text-color="#fff"
            active-text-color="#409EFF"
          >
            <el-menu-item index="/publish-center">
              <el-icon><Upload /></el-icon>
              <span>发布中心</span>
            </el-menu-item>
            <el-menu-item index="/personal-ip">
              <el-icon><Star /></el-icon>
              <span>个人 IP</span>
            </el-menu-item>
            <el-menu-item index="/general-publish">
              <el-icon><Tickets /></el-icon>
              <span>通用宣发</span>
            </el-menu-item>
            <el-menu-item index="/account-management">
              <el-icon><User /></el-icon>
              <span>账号管理</span>
            </el-menu-item>
            <el-menu-item index="/knowledge-base">
              <el-icon><Folder /></el-icon>
              <span>知识库</span>
            </el-menu-item>
          </el-menu>
        </div>
      </el-aside>

      <!-- 手机端抽屉导航 -->
      <el-drawer
        v-if="isMobile"
        v-model="mobileMenuOpen"
        direction="ltr"
        size="220px"
        :with-header="false"
        class="mobile-nav-drawer"
      >
        <div class="sidebar mobile-sidebar">
          <div class="logo">
            <h2>自媒体发布系统</h2>
          </div>
          <el-menu
            :router="true"
            :default-active="activeMenu"
            class="sidebar-menu"
            background-color="#001529"
            text-color="#fff"
            active-text-color="#409EFF"
            @select="mobileMenuOpen = false"
          >
            <el-menu-item index="/publish-center">
              <el-icon><Upload /></el-icon>
              <span>发布中心</span>
            </el-menu-item>
            <el-menu-item index="/personal-ip">
              <el-icon><Star /></el-icon>
              <span>个人 IP</span>
            </el-menu-item>
            <el-menu-item index="/general-publish">
              <el-icon><Tickets /></el-icon>
              <span>通用宣发</span>
            </el-menu-item>
            <el-menu-item index="/account-management">
              <el-icon><User /></el-icon>
              <span>账号管理</span>
            </el-menu-item>
            <el-menu-item index="/knowledge-base">
              <el-icon><Folder /></el-icon>
              <span>知识库</span>
            </el-menu-item>
          </el-menu>
        </div>
      </el-drawer>

      <el-container>
        <el-header :class="{ 'is-mobile-header': isMobile }">
          <div class="header-content">
            <div class="header-left">
              <el-icon class="toggle-sidebar" @click="handleNavToggle">
                <Menu v-if="isMobile" />
                <Fold v-else />
              </el-icon>
              <span v-if="isMobile" class="mobile-header-title">{{ mobileHeaderTitle }}</span>
            </div>
            <div class="header-right">
              <!-- 账号信息已移除 -->
            </div>
          </div>
        </el-header>
        <el-main :class="{ 'is-mobile-main': isMobile }">
          <router-view />
        </el-main>
      </el-container>
    </el-container>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'
import {
  User, Upload, Tickets, Fold, Folder, Menu, Star
} from '@element-plus/icons-vue'

const route = useRoute()

// 当前激活的菜单项
const activeMenu = computed(() => {
  return route.path
})

const mobileHeaderTitle = computed(() => {
  if (route.path === '/personal-ip') return '个人 IP'
  if (route.path === '/general-publish') return '通用宣发'
  if (route.path === '/publish-center') return '发布中心'
  if (route.path === '/account-management') return '账号管理'
  if (route.path === '/knowledge-base') return '知识库'
  return '自媒体发布系统'
})

// 侧边栏折叠状态与手机端抽屉
const isCollapse = ref(false)
const mobileMenuOpen = ref(false)
const isMobile = ref(false)

let mql = null
const updateIsMobile = (e) => {
  isMobile.value = e ? e.matches : window.innerWidth <= 768
  if (!isMobile.value) mobileMenuOpen.value = false
}

const handleNavToggle = () => {
  if (isMobile.value) {
    mobileMenuOpen.value = !mobileMenuOpen.value
  } else {
    isCollapse.value = !isCollapse.value
  }
}

onMounted(() => {
  mql = window.matchMedia('(max-width: 768px)')
  updateIsMobile(mql)
  mql.addEventListener('change', updateIsMobile)
})

onUnmounted(() => {
  if (mql) mql.removeEventListener('change', updateIsMobile)
})
</script>

<style lang="scss" scoped>
@use '@/styles/variables.scss' as *;

#app {
  min-height: 100vh;
}

.el-container {
  height: 100vh;
}

.el-aside {
  background-color: #001529;
  color: #fff;
  height: 100vh;
  overflow: hidden;
  transition: width 0.3s;
  
  .sidebar {
    display: flex;
    flex-direction: column;
    height: 100%;
    
    .logo {
      height: 60px;
      padding: 0 16px;
      display: flex;
      align-items: center;
      background-color: #002140;
      overflow: hidden;
      
      .logo-img {
        width: 32px;
        height: 32px;
        margin-right: 12px;
      }
      
      h2 {
        color: #fff;
        font-size: 16px;
        font-weight: 600;
        white-space: nowrap;
        margin: 0;
      }
    }
    
    .sidebar-menu {
      border-right: none;
      flex: 1;
      
      .el-menu-item {
        display: flex;
        align-items: center;
        
        .el-icon {
          margin-right: 10px;
          font-size: 18px;
        }
      }
    }
  }
}

.el-header {
  background-color: #fff;
  box-shadow: 0 1px 4px rgba(0, 21, 41, 0.08);
  padding: 0;
  height: 60px;
  
  .header-content {
    display: flex;
    justify-content: space-between;
    align-items: center;
    height: 100%;
    padding: 0 16px;
    
    .header-left {
      .toggle-sidebar {
        font-size: 20px;
        cursor: pointer;
        color: $text-regular;
        
        &:hover {
          color: $primary-color;
        }
      }
    }
    
    .header-right {
      .user-dropdown {
        display: flex;
        align-items: center;
        cursor: pointer;
        
        .username {
          margin: 0 8px;
          color: $text-regular;
        }
        
        .el-icon {
          font-size: 12px;
          color: $text-secondary;
        }
      }
    }
  }
}

.el-main {
  background-color: $bg-color-page;
  padding: 20px;
  overflow-y: auto;

  &.is-mobile-main {
    padding: 10px;
  }
}

.is-mobile-header {
  height: 48px !important;

  .header-left {
    display: flex;
    align-items: center;
    gap: 10px;

    .mobile-header-title {
      font-size: 16px;
      font-weight: 600;
      color: #303133;
    }
  }
}

.mobile-sidebar {
  height: 100%;
  background-color: #001529;
  color: #fff;
  display: flex;
  flex-direction: column;

  .logo {
    height: 52px;
    padding: 0 16px;
    display: flex;
    align-items: center;
    background-color: #002140;

    h2 {
      color: #fff;
      font-size: 16px;
      font-weight: 600;
      margin: 0;
    }
  }

  .sidebar-menu {
    border-right: none;
    flex: 1;
  }
}

:global(.mobile-nav-drawer .el-drawer__body) {
  padding: 0;
  background-color: #001529;
}
</style>
