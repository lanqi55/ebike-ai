<script setup>
import { onMounted, ref } from 'vue'
import { api } from './api'
import Measurements from './Measurements.vue'
import DiagnosisHistory from './DiagnosisHistory.vue'

const orders = ref([]), vehicles = ref([]), active = ref(null), error = ref(''), loading = ref(false)
const showCreate = ref(false), saving = ref(false), offset = ref(0), lab = ref(false)
const form = ref({ work_order_no: '', vehicle_id: '', reported_symptom: '', report_source: 'CUSTOMER_STATEMENT' })
const revision = ref(0)
let selectionVersion = 0
async function loadList() {
  loading.value = true
  error.value = ''
  try { orders.value = (await api(`/work-orders?limit=20&offset=${offset.value}`)).items }
  catch (e) { error.value = e.message }
  finally { loading.value = false }
}
async function select(id) {
  const version = ++selectionVersion
  error.value = ''
  try {
    const row = await api(`/work-orders/${id}`)
    if (version !== selectionVersion) return
    active.value = row
    location.hash = `order=${id}`
  } catch (e) { if (version === selectionVersion) error.value = e.message }
}
async function createOrder() {
  if (saving.value) return
  saving.value = true
  error.value = ''
  try {
    const row = await api('/work-orders', { method: 'POST', body: { ...form.value, vehicle_id: Number(form.value.vehicle_id) } })
    showCreate.value = false
    offset.value = 0
    await loadList()
    await select(row.id)
    form.value = { work_order_no: '', vehicle_id: '', reported_symptom: '', report_source: 'CUSTOMER_STATEMENT' }
    if (row.warning) error.value = row.warning
  } catch (e) { error.value = e.message }
  finally { saving.value = false }
}
async function page(delta) { offset.value = Math.max(0, offset.value + delta); await loadList() }
onMounted(async () => {
  lab.value = await api('/lab-info').then(data => data.mode === 'offline').catch(() => false)
  await loadList()
  try { vehicles.value = (await api('/vehicles')).items } catch (e) { error.value = e.message }
  const id = location.hash.match(/^#order=(\d+)$/)?.[1]
  if (id) await select(id)
})
</script>

<template>
  <div class="shell">
    <aside class="sidebar">
      <div class="brand"><span class="brand-icon">修</span><div>电动车维修工作台<small>测量 · 建议 · 人工审核</small></div></div>
      <div class="nav-active">维修工单</div>
      <div class="sidebar-note">让每条建议<br>都有可核查的依据。</div>
      <div class="mode-tag">{{ lab ? '离线演练 · 合成数据' : '本机维修工作台' }}</div>
    </aside>
    <main>
      <header class="page-header"><div><p class="eyebrow">维修记录</p><h1>从测量到判断</h1><p class="muted">保存现场证据，保留 AI 建议，由维修师确认。</p></div><button data-testid="new-order" @click="showCreate = !showCreate">新建工单</button></header>
      <div v-if="lab" class="notice">当前为离线演练：假模型与 SQLite 替身。结果不代表真实诊断质量或 MySQL 容量。</div>
      <p v-if="error" role="alert" class="error">{{ error }}</p>
      <form v-if="showCreate" class="panel create-form" @submit.prevent="createOrder">
        <h2>新建维修工单</h2>
        <div class="fields"><label>工单编号<input v-model.trim="form.work_order_no" data-testid="order-number" maxlength="32" required placeholder="例如 WO-20261202-001"></label>
          <label>已有车辆<select v-model="form.vehicle_id" data-testid="vehicle" required><option disabled value="">请选择车辆</option><option v-for="v in vehicles" :key="v.id" :value="v.id">{{ v.vehicle_code }} · {{ v.brand || '品牌未知' }}</option></select></label>
          <label>现象来源<select v-model="form.report_source"><option value="CUSTOMER_STATEMENT">客户描述</option><option value="TECHNICIAN_OBSERVATION">维修师观察</option></select></label></div>
        <p v-if="!vehicles.length" class="muted">暂无可选车辆，请先完成车辆建档。此处最多显示最近 100 辆。</p>
        <label>故障现象<textarea v-model.trim="form.reported_symptom" data-testid="symptom" maxlength="500" required placeholder="只描述观察到的现象，不提前猜测原因。"></textarea></label>
        <div class="actions"><button :disabled="saving || !vehicles.length" data-testid="save-order">{{ saving ? '保存中…' : '保存工单' }}</button><button type="button" class="secondary" @click="showCreate = false">取消</button></div>
      </form>
      <div class="workspace">
        <section class="panel order-list"><div class="section-heading"><h2>工单列表</h2><button class="text-button" :disabled="loading" @click="loadList">刷新</button></div>
          <p v-if="loading" class="muted">加载中…</p><p v-else-if="!orders.length" class="empty">暂无工单。先选择车辆，记录故障现象。</p>
          <button v-for="o in orders" :key="o.id" class="order-row" :class="{ selected: active?.id === o.id }" @click="select(o.id)"><span class="order-title">{{ o.work_order_no }}</span><span>{{ o.reported_symptom }}</span><small>{{ o.status === 'RECEIVED' ? '已接车' : o.status }} · 车辆 #{{ o.vehicle_id }}</small></button>
          <div class="pagination"><button class="secondary" :disabled="!offset || loading" @click="page(-20)">上一页</button><span>{{ offset / 20 + 1 }}</span><button class="secondary" :disabled="orders.length < 20 || loading" @click="page(20)">下一页</button></div>
        </section>
        <section v-if="active" class="detail" :key="`order-${active.id}`">
          <div class="panel"><p class="eyebrow">当前工单 · #{{ active.id }}</p><h2 data-testid="active-order">{{ active.work_order_no }}</h2><p>{{ active.reported_symptom }}</p><p class="muted">车辆 #{{ active.vehicle_id }} · 原始描述与后续诊断分别保存</p></div>
          <Measurements :order-id="active.id" :closed="['COMPLETED','CANCELLED'].includes(active.status)" @diagnosed="revision++" />
          <DiagnosisHistory :order-id="active.id" :revision="revision" />
        </section>
        <section v-else class="panel empty-detail"><span class="empty-icon">＋</span><h2>选择一张工单</h2><p class="muted">在这里录入测量、查看 AI 建议，<br>并记录维修师的审核意见。</p></section>
      </div>
      <footer>诊断审核不等于维修完工。所有建议均需结合现场检查。</footer>
    </main>
  </div>
</template>
