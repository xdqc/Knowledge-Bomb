const { test, expect } = require('@playwright/test')

async function startQuiz(page, mode) {
  // Consecutive tests share the server's per-client rate limits.
  await page.waitForTimeout(1100)
  const categoriesPromise = page.waitForResponse(response =>
    new URL(response.url()).pathname === '/hypernym'
  )
  const languagesPromise = page.waitForResponse(response => {
    const url = new URL(response.url())
    return url.pathname === '/language' && !url.search
  })
  await page.goto('/')
  expect((await categoriesPromise).status()).toBe(200)
  expect((await languagesPromise).status()).toBe(200)
  await expect(
    page.locator('#alang-form-group select option[value="en"]'),
    'Language selector did not load; check the CDN-hosted Vue dependencies.'
  ).toHaveCount(1)
  await page.locator('#alang-form-group select').selectOption('en')
  await expect(page.locator('#qlang-form-group select option[value="es"]')).toHaveCount(1)
  await page.locator('#qlang-form-group select').selectOption('es')
  await expect(page.locator('.list-hypernyms input').first()).toBeAttached()
  await page.locator('#radio-match-mode label').nth(mode).click()

  // The initial category request and the start action are rate-limited.
  await page.waitForTimeout(1100)
  const responsePromise = page.waitForResponse(response =>
    new URL(response.url()).pathname === '/next' &&
    response.request().method() === 'POST' &&
    response.request().postDataJSON().lvl === -1
  )
  await page.getByRole('button', { name: 'Picnic', exact: true }).click()
  const response = await responsePromise
  expect(response.status()).toBe(200)
  const question = await response.json()
  expect(question.q_id).toBeGreaterThan(0)
  await expect(page.locator('.title-link')).not.toBeEmpty({ timeout: 120000 })
  await expect(page.locator('.btn-choice')).toHaveCount(2, { timeout: 120000 })
  return question
}

async function answerAndEnd(page, choiceIndex, expectedAnswer) {
  const responsePromise = page.waitForResponse(response =>
    new URL(response.url()).pathname === '/next' &&
    response.request().method() === 'POST' &&
    response.request().postDataJSON().qid > 0
  )
  await page.locator('.btn-choice').nth(choiceIndex).click()
  const response = await responsePromise
  expect(response.status()).toBe(200)
  const sent = response.request().postDataJSON()
  if (expectedAnswer) {
    expect(sent.qid).toBe(expectedAnswer.qid)
    expect(sent.is_correct).toBe(expectedAnswer.correct)
  }
  const result = await response.json()
  const playedId = sent.is_correct ? sent.qid : -sent.qid
  expect(result.board[String(sent.lvl)]).toContain(playedId)
  if (expectedAnswer && expectedAnswer.hypernym) {
    expect(sent.hypernym).toEqual([expectedAnswer.hypernym])
    expect(result.q_hypernym).toBe(expectedAnswer.hypernym)
  }

  if (!Object.prototype.hasOwnProperty.call(result, 'score')) {
    await expect(page.locator('#progress-row')).toContainText('/1')
    await expect(page.locator('.btn-choice').first()).toBeEnabled({ timeout: 120000 })
    const endResponsePromise = page.waitForResponse(endResponse =>
      new URL(endResponse.url()).pathname === '/next' &&
      endResponse.request().method() === 'POST' &&
      endResponse.request().postDataJSON().lvl === 0
    )
    await page.getByRole('button', { name: 'End', exact: true }).click()
    const endResponse = await endResponsePromise
    expect(endResponse.status()).toBe(200)
    const final = await endResponse.json()
    expect(typeof final.score).toBe('number')
    expect(final.board).toEqual(result.board)
  } else {
    expect(typeof result.score).toBe('number')
  }
  await expect(page.locator('#score-alert')).toBeVisible({ timeout: 120000 })
  await expect(page.locator('#score-alert')).toContainText(/score:\s*\d/)
}

test('exact mode plays and scores a correct answer', async ({ page }) => {
  const question = await startQuiz(page, 0)
  expect(question.choices).toHaveLength(2)
  expect(question.choices[question.answer]).toBe(question.a_title)
  await expect(page.locator('.btn-choice').nth(question.answer)).toHaveText(question.a_title)
  await answerAndEnd(page, question.answer, { qid: question.q_id, correct: true })
})

test('exact mode records an incorrect answer and ends the game', async ({ page }) => {
  const question = await startQuiz(page, 0)
  expect(question.choices).toHaveLength(2)
  expect(question.answer).toBeGreaterThanOrEqual(0)
  await answerAndEnd(page, 1 - question.answer, { qid: question.q_id, correct: false })
})

test('category selection restricts the next exact-mode question', async ({ page }) => {
  const question = await startQuiz(page, 0)
  await page.locator('#btn-bomb').click()
  await page.locator('#collapse-hypernyms button[title="reverse selection"]').click()
  const food = page.locator('.list-hypernyms input[value="2095"]')
  await food.locator('..').locator('label').click()
  await expect(food).toBeChecked()
  await page.locator('#btn-bomb').click()
  await answerAndEnd(page, question.answer, {
    qid: question.q_id,
    correct: true,
    hypernym: 2095,
  })
})

test('description mode plays and scores an answer', async ({ page }) => {
  await startQuiz(page, 1)
  await answerAndEnd(page, 0)
})

test('related-concept mode plays and scores an answer', async ({ page }) => {
  await startQuiz(page, 2)
  await answerAndEnd(page, 0)
})
