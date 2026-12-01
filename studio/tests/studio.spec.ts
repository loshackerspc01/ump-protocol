import {expect, test} from '@playwright/test'
import type {Browser, Page} from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'
import {readFileSync, writeFileSync} from 'node:fs'

const accounts = JSON.parse(readFileSync('/run/ump/studio-test/accounts.json', 'utf8')) as Record<string, {token: string}>
const base = '/api/v1/studio'
const input = '  UMP   transfers verified results  '

async function login(page: Page, actor = 'developer-a', route = '/operate') {
  await page.goto(route)
  await page.getByLabel('Studio credential').fill(accounts[actor].token)
  await page.getByRole('button', {name: 'Sign in', exact: true}).click()
  await expect(page.getByLabel('Studio credential')).toBeHidden()
}

async function enterText(page: Page) {
  await page.getByRole('button', {name: 'Extractor', exact: true}).click()
  await page.getByLabel('Parameters (JSON)').fill(JSON.stringify({text: input}))
  await page.getByRole('button', {name: 'Apply task properties'}).click()
}

async function validate(page: Page) {
  await page.getByRole('button', {name: 'Validate workflow'}).click()
  await expect(page.getByText('DAG validated', {exact: true})).toBeVisible()
}

async function submit(page: Page) {
  const response = page.waitForResponse(res => res.url().endsWith('/execute') && res.request().method() === 'POST')
  await page.getByRole('button', {name: 'Request execution'}).click()
  const result = await response
  expect(result.status()).toBe(202)
  return (await result.json()).workflow_id as string
}

async function newPage(browser: Browser, actor: string, route: string) {
  const context = await browser.newContext({baseURL: process.env.UMP_STUDIO_TEST_URL ?? 'http://studio-web:8080'})
  const page = await context.newPage()
  await login(page, actor, route)
  return {context, page}
}

test('Figma frame screenshots, navigation, and no network delegation @demo', async ({page}) => {
  const calls: string[] = []
  page.on('request', req => { if (req.url().includes('/api/')) calls.push(req.url()) })
  for (const [url, title, name, nodes] of [
    ['/demo', 'System overview', 'overview', 5],
    ['/demo/workflows', 'Workflow builder', 'workflow', 4],
    ['/demo/factory', 'Dynamic Service Factory', 'factory', 0],
  ] as const) {
    const started = Date.now()
    await page.goto(url)
    await expect(page.getByRole('heading', {name: title, exact: true})).toBeVisible()
    await expect(page.locator('.graph-card')).toHaveCount(nodes)
    if (nodes) await expect(page.locator('.artifact-edge').last()).toBeVisible()
    await page.evaluate(() => document.fonts.ready)
    await expect(page.getByRole('link', {name: 'Open operational workspace'})).toBeVisible()
    await page.screenshot({path: '/proof/' + name + '.png', animations: 'disabled'})
    const metrics = await page.evaluate(() => {
      const header = document.querySelector('main .page-header')!.getBoundingClientRect()
      const sidebar = document.querySelector('.sidebar')!.getBoundingClientRect()
      const canvas = document.querySelector('.graph')?.getBoundingClientRect()
      return {headingX: header.x, headingY: header.y, sidebar: sidebar.width, graphHeight: canvas?.height}
    })
    expect(metrics).toMatchObject({headingX: 248, headingY: 24, sidebar: 224})
    if (nodes) expect(metrics.graphHeight).toBe(400)
    console.log(JSON.stringify({frame: name, nodes, readyMs: Date.now() - started, ...metrics}))
  }
  await page.getByRole('button', {name: 'Review approval'}).click()
  await expect(page.getByText('Demo review.', {exact: false})).toBeVisible()
  await page.getByRole('link', {name: 'Workflows', exact: true}).click()
  await page.getByRole('button', {name: 'Request execution'}).click()
  await expect(page.getByText('Execution is available in the operational workspace')).toBeVisible()
  expect(calls).toEqual([])
})

test('keyboard, mobile and accessibility @demo', async ({browser}) => {
  const context = await browser.newContext({baseURL: process.env.UMP_STUDIO_TEST_URL ?? 'http://studio-web:8080',
    viewport: {width: 390, height: 844}, reducedMotion: 'reduce', bypassCSP: true})
  const page = await context.newPage()
  await page.goto('/demo')
  await expect(page.getByRole('heading', {name: 'System overview'})).toBeVisible()
  await page.keyboard.press('Tab')
  await expect(page.getByRole('link', {name: 'Skip to workspace'})).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.locator('#main')).toBeFocused()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  const result = await new AxeBuilder({page}).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze()
  expect(result.violations.map(entry => ({id: entry.id, nodes: entry.nodes.map(node => node.target)}))).toEqual([])
  await page.screenshot({path: '/proof/mobile.png', fullPage: true, animations: 'disabled'})
  await context.close()
})

test('scoped session, live graph, contract checks, revisions, SSE and artifacts @operate', async ({page, browser}) => {
  expect((await page.request.get(base + '/overview')).status()).toBe(401)
  await page.goto('/operate')
  await page.getByLabel('Studio credential').fill('invalid-studio-login-authorization')
  await page.getByRole('button', {name: 'Sign in'}).click()
  await expect(page.getByRole('alert')).toContainText('rejected')
  await login(page)
  await expect(page.getByText('OPERATIONAL')).toBeVisible()
  await expect(page.getByRole('button', {name: 'UMP Runtime'})).toBeVisible()
  const denied = await page.evaluate(async () => {
    const response = await fetch('/api/v1/studio/session', {method: 'DELETE'})
    return response.status
  })
  expect(denied).toBe(403)
  await page.getByRole('link', {name: 'Microservices', exact: true}).click()
  await expect(page.getByRole('button', {name: 'extractor', exact: true})).toBeVisible()
  await page.getByRole('link', {name: 'Workflows', exact: true}).click()
  await expect(page.getByLabel('Registered service').locator('option', {hasText: 'extractor'})).toHaveCount(1)
  await page.getByRole('button', {name: 'Document workflow'}).click()
  await enterText(page)

  await page.getByRole('button', {name: 'Extractor', exact: true}).click()
  await page.getByLabel('Additional slot').fill('cycle')
  await page.getByLabel('Source task').selectOption('report')
  await page.getByRole('button', {name: 'Apply task properties'}).click()
  await page.getByRole('button', {name: 'Validate workflow'}).click()
  await expect(page.getByRole('alert')).toContainText('cycle')
  await page.getByRole('combobox', {name: 'cycle', exact: true}).selectOption('')
  await page.getByRole('button', {name: 'Apply task properties'}).click()

  await validate(page)
  await page.getByRole('button', {name: 'Save draft'}).click()
  await expect(page.getByText('Draft saved', {exact: true})).toBeVisible()
  const [download] = await Promise.all([page.waitForEvent('download'),
    page.getByRole('button', {name: 'Export JSON'}).click()])
  const exported = JSON.parse(readFileSync(await download.path(), 'utf8'))
  expect(exported.tasks).toHaveLength(4)
  await page.locator('input[type=file]').setInputFiles({name: 'imported.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(exported))})
  await expect(page.getByLabel('Draft title')).toHaveValue('imported')
  await validate(page)
  const id = await submit(page)
  await expect(page.getByRole('heading', {name: 'Workflow execution'})).toBeVisible()
  await expect(page.getByRole('button', {name: 'Inspect report artifact'})).toBeVisible({timeout: 30000})
  await page.getByRole('button', {name: 'Inspect report artifact'}).click()
  await expect(page.getByRole('heading', {name: 'Artifact report'})).toBeVisible()
  await expect(page.locator('pre').last()).toContainText('"words": 4')
  await expect(page.getByRole('region', {name: 'Execution events'}).getByText('workflow.completed', {exact: true})).toBeVisible()
  const snapshot = await (await page.request.get(base + '/workflows/' + id)).json()
  const artifact = snapshot.tasks.report.artifact.artifact_id as string
  const events = await (await page.request.get(base + '/events?workflow_id=' + id)).json()
  expect(events.items.length).toBeGreaterThan(3)
  expect(new Set(events.items.map((item: {message_id: string}) => item.message_id)).size).toBe(events.items.length)
  expect((await (await page.request.get(base + '/events?workflow_id=' + id + '&after=' + events.next_after)).json()).items).toEqual([])

  const other = await newPage(browser, 'viewer-b', '/operate/artifacts')
  expect((await other.page.request.get(base + '/artifacts/' + artifact)).status()).toBe(404)
  expect((await other.page.request.get(base + '/workflows/' + id)).status()).toBe(404)
  expect((await (await other.page.request.get(base + '/events?workflow_id=' + id)).json()).items).toEqual([])
  await other.context.close()
  await page.getByRole('link', {name: 'Security & Audit'}).click()
  await expect(page.getByText('workflow.submission_requested')).toBeVisible()
  await page.getByRole('link', {name: 'Memory & Knowledge'}).click()
  await expect(page.getByText('No authorized memory records.')).toBeVisible()
  await page.getByLabel('Query').fill('missing fixture')
  await page.getByRole('button', {name: 'Search knowledge'}).click()
  await expect(page.getByText('No authorized matches.')).toBeVisible()
  await page.getByRole('link', {name: 'Adaptive Intelligence'}).click()
  await expect(page.locator('pre')).toContainText('recommendations')
  await page.getByRole('link', {name: 'Settings'}).click()
  await page.getByRole('button', {name: 'Sign out'}).click()
  await expect(page.getByLabel('Studio credential')).toBeVisible()
  expect((await page.request.get(base + '/overview')).status()).toBe(401)
})

test('real missing capability reaches Factory @factory-start', async ({page}) => {
  await login(page, 'developer-a', '/operate/workflows')
  await expect(page.getByLabel('Registered service').locator('option', {hasText: 'normalizer'})).toHaveCount(1)
  await page.getByRole('button', {name: 'Factory workflow'}).click()
  await enterText(page)
  await validate(page)
  await expect(page.getByText('Factory approval required for analyze.')).toBeVisible()
  const id = await submit(page)
  await expect(page.getByText('analyze · WAITING CAPABILITY')).toBeVisible({timeout: 25000})
  await page.getByRole('link', {name: 'Dynamic Factory', exact: true}).click()
  await expect(page.getByRole('heading', {name: 'Provisioning lifecycle'})).toBeVisible({timeout: 20000})
  await expect(page.getByRole('button', {name: 'Review approval'})).toBeDisabled()
  const requests = await (await page.request.get(base + '/factory/requests')).json()
  const found = requests.items.find((item: {workflow_id: string}) => item.workflow_id === id)
  expect(found.capability).toBe('factory.statistics')
  writeFileSync('/proof/factory-id', found.id + '\n')
  writeFileSync('/proof/workflow-id', id + '\n')
  await page.screenshot({path: '/proof/operational-factory.png'})
})

test('exact digest and approval identity, including stale digest rejection @factory-approve', async ({browser}) => {
  const id = process.env.UMP_TEST_FACTORY_ID!
  const route = '/operate/factory?request=' + id
  const author = await newPage(browser, 'developer-a', route)
  await expect(author.page.getByText('AWAITING APPROVAL', {exact: true})).toBeVisible()
  await expect(author.page.getByRole('button', {name: 'Review approval'})).toBeDisabled()
  const auth = await (await author.page.request.get(base + '/session')).json()
  const operation = (page: Page, csrf: string, digest: string) => page.evaluate(async args => {
    const response = await fetch('/api/v1/studio/factory/requests/' + args.id + '/decision', {method: 'POST', headers: {
      'Content-Type': 'application/json', 'X-Studio-CSRF': args.csrf,
    }, body: JSON.stringify({image_digest: args.digest, grant: true})})
    return response.status
  }, {id, csrf, digest})
  expect(await operation(author.page, auth.csrf, 'sha256:' + 'f'.repeat(64))).toBe(403)
  await author.context.close()
  const reviewer = await newPage(browser, 'approver-a', route)
  const session = await (await reviewer.page.request.get(base + '/session')).json()
  expect(await operation(reviewer.page, session.csrf, 'sha256:' + 'f'.repeat(64))).toBe(409)
  await reviewer.page.getByRole('button', {name: 'Contract report · SBOM · scan'}).click()
  await expect(reviewer.page.locator('pre')).toContainText('security')
  const [inventory] = await Promise.all([
    reviewer.page.waitForEvent('download'),
    reviewer.page.getByRole('link', {name: 'Download SBOM'}).click(),
  ])
  const bom = JSON.parse(readFileSync(await inventory.path(), 'utf8'))
  expect(bom.bomFormat).toBe('CycloneDX')
  expect(bom.components.length).toBeGreaterThan(0)
  await reviewer.page.getByRole('button', {name: 'Review approval'}).click()
  await reviewer.page.getByLabel('Factory operator credential').fill(readFileSync('/run/ump/factory-operators/policy', 'utf8').trim())
  await reviewer.page.getByRole('button', {name: 'Confirm exact image approval'}).click()
  await expect(reviewer.page.getByText('APPROVED', {exact: true}).first()).toBeVisible({timeout: 20000})
  await reviewer.page.evaluate(() => scrollTo(0, 0))
  await reviewer.page.screenshot({path: '/proof/operational-approval.png', fullPage: true})
  await reviewer.context.close()
})

test('activated capability is visible and the original workflow resumes @factory-resume', async ({page}) => {
  const id = process.env.UMP_TEST_WORKFLOW_ID!
  await login(page, 'developer-a', '/operate/workflows?execution=' + id)
  await expect(page.getByRole('button', {name: 'Inspect report artifact'})).toBeVisible({timeout: 35000})
  await page.getByRole('button', {name: 'Inspect report artifact'}).click()
  await expect(page.locator('pre').last()).toContainText('4 words')
  const execution = await (await page.request.get(base + '/workflows/' + id)).json()
  expect(execution.layout.normalize).toEqual({x: 297, y: 112})
  await page.screenshot({path: '/proof/operational-execution.png', fullPage: true})
  await page.getByRole('link', {name: 'Microservices', exact: true}).click()
  await expect(page.getByRole('button', {name: 'stats-v1', exact: true})).toBeVisible()
})
