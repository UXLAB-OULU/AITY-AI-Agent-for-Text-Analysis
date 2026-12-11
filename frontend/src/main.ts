// App entry: Pinia, router, PrimeVue (Aura preset, light only), Toast and the tooltip directive.
import './styles/base.css'

import { createPinia } from 'pinia'
import PrimeVue from 'primevue/config'
import ToastService from 'primevue/toastservice'
import Tooltip from 'primevue/tooltip'
import { createApp } from 'vue'

import App from './App.vue'
import router from './router'
import { primeVueOptions } from './theme'

const app = createApp(App)
app.use(createPinia())
app.use(router)
app.use(PrimeVue, primeVueOptions)
app.use(ToastService)
app.directive('tooltip', Tooltip)
app.mount('#app')
