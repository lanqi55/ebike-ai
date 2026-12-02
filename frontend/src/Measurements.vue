<script setup>
import { onMounted, ref } from 'vue'
import { api, clearPending, submitOnce } from './api'
const props = defineProps({ orderId: Number, closed: Boolean })
const emit = defineEmits(['diagnosed'])
const rows = ref([]), selected = ref([]), busy = ref(false), error = ref(''), notice = ref('')
const form = ref({ target_label: '', metric_code: 'VOLTAGE', measurement_value: '', unit_code: 'V', source_type: 'MANUAL_INSTRUMENT', condition_note: '' })
async function load() { rows.value = (await api(`/work-orders/${props.orderId}/measurements`)).items }
function unit() { form.value.unit_code = { VOLTAGE: 'V', CURRENT: 'A', RESISTANCE: 'OHM' }[form.value.metric_code] }
async function save() {
  if (busy.value) return
  busy.value = true; error.value = ''; notice.value = ''
  try {
    await submitOnce(`measurement-${props.orderId}`, form.value, body => api(`/work-orders/${props.orderId}/measurements`, { method: 'POST', body }))
    await load(); notice.value = '测量已保存，请勾选本次诊断使用的记录。'
    form.value.measurement_value = ''
  } catch (e) { error.value = e.message } finally { busy.value = false }
}
async function diagnose() {
  if (busy.value) return
  busy.value = true; error.value = ''; notice.value = '正在诊断，请勿重复提交。'
  try {
    const row = await submitOnce(`diagnosis-${props.orderId}`, { measurement_ids: [...selected.value].sort((a,b) => a-b) }, body => api(`/work-orders/${props.orderId}/diagnoses`, { method: 'POST', body }))
    notice.value = row.execution_status === 'FAILED' ? `诊断未完成：${row.error_code}。失败记录已保存。` : '诊断已保存，请查看下方建议并人工审核。'
  } catch (e) { error.value = e.message; notice.value = '' }
  finally { busy.value = false; emit('diagnosed') }
}
function resetPending() {
  clearPending(`measurement-${props.orderId}`); clearPending(`diagnosis-${props.orderId}`)
  error.value = ''; notice.value = '下一次提交将使用新请求编号。'
}
onMounted(() => load().catch(e => { error.value = e.message }))
</script>
<template>
  <section class="panel">
    <h2>测量与证据</h2><p class="muted">未知数值不录入；0 是真实读数。请准确标记模拟数据。</p>
    <p v-if="error" role="alert" class="error">{{ error }}</p><p v-if="notice" role="status" class="notice">{{ notice }}</p>
    <form @submit.prevent="save"><fieldset :disabled="busy || closed">
      <div class="fields"><label>测点<input v-model.trim="form.target_label" data-testid="target" required maxlength="100" placeholder="例如转换器输出端"></label><label>测量项目<select v-model="form.metric_code" @change="unit"><option value="VOLTAGE">电压 · V</option><option value="CURRENT">电流 · A</option><option value="RESISTANCE">电阻 · Ω</option></select></label></div>
      <div class="fields"><label>读数<input v-model="form.measurement_value" data-testid="reading" type="number" step="0.000001" required placeholder="未测量时留空"></label><label>数据来源<select v-model="form.source_type" data-testid="measurement-source"><option value="MANUAL_INSTRUMENT">仪器实测</option><option value="SIMULATOR">模拟数据</option><option value="ESP32">ESP32 采集</option><option value="IMPORTED_RECORD">导入记录</option><option value="OTHER">其他</option></select></label></div>
      <label>测量条件<input v-model.trim="form.condition_note" maxlength="500" placeholder="如空载、带载、修前；未知可留空"></label>
      <button class="secondary" data-testid="save-measurement">保存测量</button>
    </fieldset></form>
    <div class="measurement-list"><p v-if="!rows.length" class="empty">暂无测量记录。无测量也可请求建议，但应明确证据不足。</p>
      <label v-for="row in rows" :key="row.id" class="measurement-row"><input v-model="selected" :value="row.id" type="checkbox" :disabled="busy || closed" data-testid="measurement-check"><span><strong>{{ row.target_label }}</strong><small>{{ row.source_type === 'SIMULATOR' ? '模拟数据' : row.source_type }} · {{ row.condition_note || '条件未记录' }}</small></span><strong>{{ row.measurement_value }} {{ row.unit_code }}</strong></label>
    </div>
    <div class="actions"><button data-testid="diagnose" :disabled="busy || closed" @click="diagnose">{{ busy ? '处理中…' : '使用选定证据诊断' }}</button><span class="muted">已选 {{ selected.length }} 条</span></div>
    <button v-if="error" class="text-button" :disabled="busy" @click="resetPending">已查询历史，开启新请求</button>
  </section>
</template>
