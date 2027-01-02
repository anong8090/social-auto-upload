import { createRouter, createWebHashHistory } from 'vue-router'
import PublishCenter from '../views/PublishCenter.vue'
import PublishHistory from '../views/PublishHistory.vue'
import AccountManagement from '../views/AccountManagement.vue'
import MaterialManagement from '../views/MaterialManagement.vue'
import DataCenter from '../views/DataCenter.vue'
import KnowledgeBase from '../views/KnowledgeBase.vue'
import About from '../views/About.vue'

const routes = [
  {
    path: '/',
    redirect: '/publish-center'
  },
  {
    path: '/publish-center',
    name: 'PublishCenter',
    component: PublishCenter
  },
  {
    path: '/personal-ip',
    name: 'PersonalIP',
    component: PublishHistory,
    props: { fixedLine: 'personal' }
  },
  {
    path: '/ip-report',
    redirect: { path: '/personal-ip', query: { tab: 'report' } }
  },
  {
    path: '/general-publish',
    name: 'GeneralPublish',
    component: PublishHistory,
    props: { fixedLine: 'general' }
  },
  {
    path: '/publish-history',
    redirect: '/personal-ip'
  },
  {
    path: '/account-management',
    name: 'AccountManagement',
    component: AccountManagement
  },
  {
    path: '/material-management',
    name: 'MaterialManagement',
    component: MaterialManagement
  },
  {
    path: '/knowledge-base',
    name: 'KnowledgeBase',
    component: KnowledgeBase
  },
  {
    path: '/data-center',
    name: 'DataCenter',
    component: DataCenter
  },
  {
    path: '/about',
    name: 'About',
    component: About
  }
]

const router = createRouter({
  history: createWebHashHistory(),
  routes
})

export default router