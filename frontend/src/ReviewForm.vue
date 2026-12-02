<script setup>
import { ref } from 'vue'
import { api } from './api'
const props = defineProps({ orderId: Number, diagnosisId: Number })
const emit = defineEmits(['saved'])
const decision = ref('ACCEPTED'), note = ref(''), replacement = ref(''), busy = ref(false), error = ref('')
async function save() {
  if (busy.value) return
  busy.value = true; error.value = ''
  try {
    await api(`/work-orders/${props.orderId}/diagnoses/${props.diagnosisId}/review`, {method:'PUT', body:{
      decision:decision.value, review_note:note.value || null, replacement_text:decision.value === 'CORRECTED' ? replacement.value : null,
    }})
    emit('saved')
  } catch (e) { error.value = e.message } finally { busy.value = false }
}
</script>
<template>
  <form class="review-form" @submit.prevent="save"><fieldset :disabled="busy">
    <label>维修师审核<select v-model="decision" data-testid="review-decision"><option value="ACCEPTED">接受建议</option><option value="CORRECTED">修正建议</option><option value="REJECTED">驳回建议</option></select></label>
    <label>审核理由<textarea v-model.trim="note" data-testid="review-note" :required="decision !== 'ACCEPTED'" maxlength="2000" placeholder="记录现场核查依据"></textarea></label>
    <label v-if="decision === 'CORRECTED'">修正后的判断<textarea v-model.trim="replacement" data-testid="replacement" required maxlength="5000"></textarea></label>
    <p class="muted">请由维修师核查后提交。审核保留原文，不自动作为维修完工记录。</p>
    <p v-if="error" role="alert" class="error">{{ error }}</p><button data-testid="save-review">{{ busy ? '保存中…' : '保存人工审核' }}</button>
  </fieldset></form>
</template>
