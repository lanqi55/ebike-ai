export async function api(path, options = {}) {
  let response
  try {
    response = await fetch(path, {
      ...options,
      headers: { 'Content-Type': 'application/json' },
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    })
  } catch {
    throw new Error('连接中断，保存结果可能未知。请先查询记录；再次提交会复用原请求编号。')
  }
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    const error = new Error(data.detail?.message || '请求未完成，请核对必填项、数值和服务配置。')
    error.code = data.detail?.code
    error.status = response.status
    throw error
  }
  return data
}

export async function submitOnce(key, payload, operation) {
  // 将未确认请求的编号保留到刷新之后；相同编号不能对应不同内容。
  const storageKey = `ebike-pending-${key}`
  const text = JSON.stringify(payload)
  const pending = JSON.parse(sessionStorage.getItem(storageKey) || 'null')
  if (pending && pending.payload !== text) {
    throw new Error('上次提交结果尚未确认。请恢复原内容重试或查询历史后开启新请求。')
  }
  const request = pending || { id: crypto.randomUUID(), payload: text }
  sessionStorage.setItem(storageKey, JSON.stringify(request))
  try {
    const result = await operation({ ...payload, request_id: request.id })
    sessionStorage.removeItem(storageKey)
    return result
  } catch (error) {
    if (error.status === 422 || error.status === 404) sessionStorage.removeItem(storageKey)
    throw error
  }
}

export function clearPending(key) {
  sessionStorage.removeItem(`ebike-pending-${key}`)
}
