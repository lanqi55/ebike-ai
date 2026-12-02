import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 浏览器使用同源路径；开发代理只指向本机后端。
export default defineConfig({
  plugins: [vue()],
  server: { proxy: Object.fromEntries(['/work-orders', '/vehicles', '/lab-info'].map(path => [path, 'http://127.0.0.1:18007'])) },
})
