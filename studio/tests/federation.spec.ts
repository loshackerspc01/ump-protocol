import {expect, test} from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'
import {readFileSync} from 'node:fs'

const accounts = JSON.parse(readFileSync('/run/ump/studio-test/accounts.json', 'utf8')) as Record<string, {token: string}>
const base = '/api/v1/studio'

test('authorized topology, catalog, live events and owner-scoped remote lineage @federation', async ({page, browser}) => {
  const workflow = process.env.UMP_FED_TEST_WORKFLOW
  expect(workflow).toBeTruthy()
  expect((await page.request.get(base + '/federation')).status()).toBe(401)
  await page.goto('/operate/federation')
  await page.getByLabel('Studio credential').fill(accounts['developer-a'].token)
  await page.getByRole('button', {name: 'Sign in', exact: true}).click()
  await expect(page.getByRole('heading', {name: 'Federation', exact: true})).toBeVisible()
  await expect(page.getByRole('heading', {name: 'Remote capability directory'})).toBeVisible()
  await expect(page.getByText('federation.classifier', {exact: false})).toBeVisible()
  await expect(page.getByRole('region', {name: 'Federation events'}).getByText('live', {exact: true})).toBeVisible()
  await page.getByRole('list', {name: 'Direct peers'}).getByRole('button', {name: 'ump-b'}).click()
  await expect(page.getByRole('region', {name: 'ump-b'})).toContainText('domain-b')
  await page.getByLabel('Workflow ID').fill(workflow!)
  await page.getByRole('button', {name: 'Inspect remote tasks'}).click()
  const remote = page.getByRole('region', {name: 'Remote executions'})
  await remote.locator('summary').filter({hasText: 'classify'}).click()
  await expect(remote.locator('details[open]').getByText('Result SHA-256', {exact: true})).toBeVisible()
  await expect(remote.getByText('COMPLETED')).toHaveCount(2)
  await page.evaluate(() => document.fonts.ready)
  expect(await page.evaluate(() => ({
    sidebar: document.querySelector('.sidebar')?.getBoundingClientRect().width,
    workspaceX: document.querySelector('.page-header')?.getBoundingClientRect().x,
    canvas: document.querySelector('.graph')?.getBoundingClientRect().height,
  }))).toEqual({sidebar: 224, workspaceX: 248, canvas: 400})
  await page.screenshot({path: '/proof/federation.png', fullPage: true, animations: 'disabled'})

  const context = await browser.newContext({baseURL: process.env.UMP_STUDIO_TEST_URL,
    viewport: {width: 390, height: 844}, reducedMotion: 'reduce', bypassCSP: true})
  const mobile = await context.newPage()
  await mobile.goto('/operate/federation')
  const auth = await mobile.request.post(base + '/session', {data: {token: accounts['viewer-b'].token}})
  expect(auth.ok()).toBeTruthy()
  expect((await mobile.request.get(base + '/federation/executions/' + workflow)).status()).toBe(404)
  await mobile.reload()
  await expect(mobile.getByRole('heading', {name: 'Federation', exact: true})).toBeVisible()
  await expect(mobile.getByRole('heading', {name: 'Federation topology'})).toBeVisible()
  expect(await mobile.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  const result = await new AxeBuilder({page: mobile}).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze()
  expect(result.violations.map(item => item.id)).toEqual([])
  await mobile.screenshot({path: '/proof/federation-mobile.png', fullPage: true, animations: 'disabled'})
  await context.close()
})
