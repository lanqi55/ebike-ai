<script setup>
import { onMounted, ref, watch } from 'vue'
import { api } from './api'
import ReviewForm from './ReviewForm.vue'
const props = defineProps({ orderId: Number, revision: Number })
const rows = ref([]), error = ref('')
async function load() {
  error.value = ''
  try { rows.value = (await api(`/work-orders/${props.orderId}/diagnoses`)).items }
  catch (e) { error.value = e.message }
}
onMounted(load); watch(() => props.revision, load)
</script>
<template>
  <section class="panel"><div class="section-heading"><h2>诊断与人工审核</h2><button class="text-button" @click="load">查询最新记录</button></div>
    <p v-if="error" role="alert" class="error">{{ error }}</p><p v-if="!rows.length" class="empty">尚未发起诊断。</p>
    <article v-for="row in rows" :key="row.id" class="diagnosis" data-testid="diagnosis-card">
      <div class="section-heading"><strong>{{ row.producer_type === 'AI' ? 'AI 原始建议' : '维修师修正结论' }} #{{ row.id }}</strong><span class="badge" :class="{ failure: row.execution_status === 'FAILED' }">{{ {RUNNING:'处理中', SUCCEEDED:'已保存', FAILED:'诊断失败'}[row.execution_status] }}</span></div>
      <p class="answer" data-testid="diagnosis-answer">{{ row.conclusion_text }}</p>
      <p v-if="row.error_code" class="error">{{ row.error_code }}</p>
      <p class="muted">{{ row.model_name || '人工记录' }} · {{ row.created_at }}<br>关联 {{ row.evidence_json?.length || 0 }} 条测量；保存建议不代表已确认故障。</p>
      <details><summary>查看本次证据与执行记录</summary><pre>{{ JSON.stringify({measurements:row.evidence_json, result:row.result_json}, null, 2) }}</pre></details>
      <div v-if="row.review" class="reviewed" data-testid="review-saved">人工审核：{{ {ACCEPTED:'接受建议',CORRECTED:'修正建议',REJECTED:'驳回建议'}[row.review.decision] }}<p>{{ row.review.review_note }}</p></div>
      <ReviewForm v-else-if="row.producer_type === 'AI' && row.execution_status === 'SUCCEEDED'" :order-id="orderId" :diagnosis-id="row.id" @saved="load" />
    </article>
  </section>
</template>
