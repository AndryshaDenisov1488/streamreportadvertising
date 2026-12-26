import { expect, test, type Page, type WebSocketRoute } from '@playwright/test'

test.use({ serviceWorkers: 'block' })

async function useSyntheticUser(page: Page, role: 'OPERATOR' | 'STREAM_MANAGER') {
  await page.addInitScript(() => localStorage.setItem('access_token', 'synthetic'))
  await page.route('**/api/**', route => {
    const user = { id: 'tester', email: 'test@example.invalid', first_name: 'Тест', last_name: 'Проверка',
      is_active: true, onboarding_completed: true, role }
    return route.fulfill({ json: route.request().url().endsWith('/auth/me') ? { user } : [] })
  })
}

test('operator can retry a failed list without seeing a false empty state', async ({ page }) => {
  await useSyntheticUser(page, 'OPERATOR')
  let failed = true
  await page.route('**/api/v1/stream-events', route => route.fulfill(
    failed ? { status: 500, json: { detail: 'Synthetic failure' } } : { json: [] }
  ))
  await page.goto('/operator')
  const empty = page.getByText('Нет мероприятий в выбранном периоде')
  await expect(page.getByText('Не удалось загрузить мероприятия')).toBeVisible()
  await expect(empty).not.toBeVisible()
  failed = false
  await page.getByRole('button', { name: 'Повторить' }).click()
  await expect(empty).toBeVisible()
})

test('manager retains draft across reconnect and targets the ended session', async ({ page }) => {
  await useSyntheticUser(page, 'STREAM_MANAGER')
  let socket: WebSocketRoute | undefined
  let connections = 0
  let reads = 0
  let selected = ''
  let title = 'Тестовый эфир'
  let version = 'a'.repeat(64)
  let rejectedVersion = ''
  await page.routeWebSocket('**/ws/stream-events/**', ws => {
    socket = ws
    connections++
    ws.onMessage(() => ws.send(JSON.stringify({ type: 'presence', payload: { viewers: 1 } })))
  })
  await page.route('**/api/v1/stream-events/demo', route => {
    if (route.request().method() === 'PATCH') {
      rejectedVersion = route.request().postDataJSON().expected_version
      return route.fulfill({ status: 409, json: { detail: 'Данные мероприятия изменились' } })
    }
    reads++
    return route.fulfill({ json: {
      id: 'demo', title, edit_version: version, duration_days: 1, start_date: '2026-10-10', days: [{ day_index: 1 }],
      active_broadcasts: [{ id: 'live', day_index: 1, started_at: '2026-10-10T10:00:00Z' }],
      ended_broadcasts: [{ id: 'ended', day_index: 1, started_at: '2026-10-10T09:00:00Z' }],
    } })
  })
  await page.route('**/broadcast/actual-start', route => {
    selected = route.request().postDataJSON().broadcast_session_id
    return route.fulfill({ json: {} })
  })
  await page.goto('/manager/demo')
  const field = page.getByLabel('Название', { exact: true })
  await expect(field).toHaveValue(title)
  await field.fill('Черновик')
  const previous = reads
  title = 'Новая версия'
  version = 'b'.repeat(64)
  await expect.poll(() => connections).toBeGreaterThan(0)
  await socket!.close()
  await expect.poll(() => reads).toBeGreaterThan(previous)
  await expect(field).toHaveValue('Черновик')
  await page.getByRole('button', { name: 'Загрузить с сервера' }).click()
  await expect(field).toHaveValue(title)
  // An edit in a second tab must be visible even on an uninterrupted socket.
  await field.fill('Локальные правки')
  version = 'c'.repeat(64)
  title = 'Правки из второй вкладки'
  await socket!.send(JSON.stringify({ type: 'stream_updated', payload: { stream_id: 'demo' } }))
  const save = page.getByRole('button', { name: /Сохранить$/ })
  await expect(save).toBeDisabled()
  await expect(field).toHaveValue('Локальные правки')
  await page.getByRole('button', { name: 'Загрузить с сервера' }).click()
  await expect(field).toHaveValue(title)
  // Even if WS is lost between GET and PATCH, the stale write must fail safely.
  await field.fill('Сохранить черновик')
  version = 'd'.repeat(64)
  title = 'Новые изменения'
  await save.click()
  await expect.poll(() => rejectedVersion).toBe('c'.repeat(64))
  await expect(save).toBeDisabled()
  await expect(field).toHaveValue('Сохранить черновик')
  await page.getByRole('button', { name: 'Загрузить с сервера' }).click()
  await expect(field).toHaveValue(title)
  await page.getByRole('button', { name: 'Применить' }).last().click()
  await expect.poll(() => selected).toBe('ended')
})
