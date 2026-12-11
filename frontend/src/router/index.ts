// Routes and the login guard: GET /auth/me once on load decides between the app and the login page.
import { createRouter, createWebHistory, type RouteLocationNormalized } from 'vue-router'

import { onUnauthorized } from '@/api/client'
import { useApiKeysStore } from '@/stores/apikeys'
import { useAuthStore } from '@/stores/auth'
import { useSessionsStore } from '@/stores/sessions'
import { useWorkspaceStore } from '@/stores/workspace'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/pages/LoginPage.vue'),
      meta: { public: true },
    },
    { path: '/', name: 'home', component: () => import('@/pages/SessionsPage.vue') },
    {
      path: '/sessions/:sid',
      component: () => import('@/pages/WorkspacePage.vue'),
      children: [
        {
          path: '',
          name: 'workspace',
          component: () => import('@/components/workspace/ResultsList.vue'),
        },
        {
          path: 'analyses/:aid',
          name: 'analysis',
          component: () => import('@/components/results/AnalysisResultView.vue'),
        },
        {
          path: 'comparisons/:cid',
          name: 'comparison',
          component: () => import('@/components/results/ComparisonResultView.vue'),
        },
        {
          path: 'syntheses/:yid',
          name: 'synthesis',
          component: () => import('@/components/results/SynthesisResultView.vue'),
        },
      ],
    },
    { path: '/api-keys', name: 'apikeys', component: () => import('@/pages/ApiKeysPage.vue') },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

/** Drop every user-owned store (logout or an expired cookie). */
export function clearUserState(): void {
  useWorkspaceStore().reset()
  useSessionsStore().reset()
  useApiKeysStore().reset()
}

function loginTarget(to: RouteLocationNormalized) {
  return to.fullPath === '/'
    ? { name: 'login' }
    : { name: 'login', query: { redirect: to.fullPath } }
}

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  if (!auth.checked) {
    try {
      await auth.loadMe()
    } catch {
      auth.forget() // server unreachable: the login page shows the error on submit
    }
  }
  if (to.meta.public) return auth.user ? { name: 'home' } : true
  return auth.user ? true : loginTarget(to)
})

// Any 401 outside login and /auth/me: the cookie expired or was revoked (logout elsewhere).
onUnauthorized(() => {
  useAuthStore().forget()
  clearUserState()
  const current = router.currentRoute.value
  if (!current.meta.public) void router.push(loginTarget(current))
})

export default router
