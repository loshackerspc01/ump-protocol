import {expect, test} from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'
import {readFileSync} from 'node:fs'

const endpoint = '/api/v1/studio/infrastructure/deployments'

test('Kubernetes inventory is real, read-only, and scoped to infrastructure operators @infrastructure', async ({page, browser}) => {
  const accounts = JSON.parse(readFileSync('/run/ump/studio-test/accounts.json', 'utf8')) as Record<string, {token: string}>
  expect((await page.request.get(endpoint)).status()).toBe(401)
  await page.goto('/operate/infrastructure')
  await page.getByLabel('Studio credential').fill(accounts['approver-a'].token)
  await page.getByRole('button', {name: 'Sign in', exact: true}).click()
  await expect(page.getByRole('heading', {name: 'Infrastructure overview'})).toBeVisible()

  const response = await page.request.get(endpoint)
  expect(response.ok()).toBeTruthy()
  const inventory = await response.json()
  expect(inventory.namespace).toBe('ump-lab')
  expect(inventory.partial).toBe(false)
  expect(inventory.items).toContainEqual(expect.objectContaining({name: 'runtime', desired: 2, ready: 2}))
  const runtime = page.getByRole('button', {name: 'runtime', exact: true})
  await runtime.click()
  await expect(runtime).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByText(/ump8-.*@sha256:/)).toBeVisible()
  expect((await page.request.post(endpoint)).status()).toBe(405)
  await page.evaluate(() => document.fonts.ready)
  await page.screenshot({path: '/proof/infrastructure.png', fullPage: true, animations: 'disabled'})

  const context = await browser.newContext({baseURL: process.env.UMP_STUDIO_TEST_URL,
    viewport: {width: 390, height: 844}, reducedMotion: 'reduce', bypassCSP: true})
  const mobile = await context.newPage()
  await mobile.goto('/operate/infrastructure')
  await mobile.getByLabel('Studio credential').fill(accounts['approver-a'].token)
  await mobile.getByRole('button', {name: 'Sign in', exact: true}).click()
  await expect(mobile.getByRole('heading', {name: 'Deployments', exact: true})).toBeVisible()
  expect(await mobile.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  const accessibility = await new AxeBuilder({page: mobile}).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze()
  expect(accessibility.violations.map(item => item.id)).toEqual([])
  await mobile.screenshot({path: '/proof/infrastructure-mobile.png', fullPage: true, animations: 'disabled'})
  await context.close()

  const developer = await browser.newContext({baseURL: process.env.UMP_STUDIO_TEST_URL})
  const unauthorized = await developer.newPage()
  await unauthorized.goto('/operate')
  await unauthorized.getByLabel('Studio credential').fill(accounts['developer-a'].token)
  await unauthorized.getByRole('button', {name: 'Sign in', exact: true}).click()
  await expect.poll(async () => (await unauthorized.request.get(endpoint)).status()).toBe(403)
  await expect(unauthorized.getByRole('link', {name: 'Infrastructure', exact: true})).toHaveCount(0)
  await developer.close()
})
