export type Block = 'hero' | 'coupon' | 'products'
export type Scope = Block | 'claimLabel' | 'claimedLabel' | ''
export type Identity = 'member' | 'guest' | 'regular'
export type View = 'editor' | 'history' | 'replay'

export interface Config {
  title: string
  subtitle: string
  threshold: number
  discount: number
  stock: number
  membersOnly: boolean
  startsAt: string
  claimLabel: string
  claimedLabel: string
  recoverTimeout: boolean
  blocks: Block[]
}
export interface Version { revision: number; note: string }
export interface State {
  revision: number
  config: Config
  published: number | null
  versions: Version[]
  strategy: Record<string, unknown>
}
export interface Comparison {
  baseline: number; oldImprover: number; newImprover: number; total: number
  budgetPerBranch: number; calibrationTrials: number; protocol: string
}
export interface Report {
  comparison?: Comparison
  before: number
  after: number
  total: number
  steps: { title: string; detail: string }[]
}
export interface Claim { claimed: boolean; remaining: number }

export const blockNames: Record<Block, string> = {
  hero: '活动头图', coupon: '领券组件', products: '商品列表'
}
export const identityNames: Record<Identity, string> = {
  member: '会员', guest: '未登录', regular: '普通用户'
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message) }
}

export async function api<T>(path: string, method: 'GET' | 'PUT' | 'POST' = 'GET', body?: unknown): Promise<T> {
  const endpoint = path.split('?', 1)[0]
  const isClaim = endpoint === '/api/claim' || endpoint === '/api/preview/claim'
  const controller = isClaim ? new AbortController() : undefined
  const deadline = controller && window.setTimeout(() => controller.abort(), 6000)
  try {
    const response = await fetch(path, {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: 'no-store',
      signal: controller?.signal
    })
    if (!response.ok) {
      const problem: unknown = await response.json().catch(() => null)
      const detail = problem && typeof problem === 'object' && 'detail' in problem ? problem.detail : null
      throw new ApiError(response.status, typeof detail === 'string' ? detail : '请求未完成（HTTP ' + response.status + '）')
    }
    // Keep the deadline active until the entire response body has arrived.
    return await response.json() as T
  } catch (error) {
    if (controller?.signal.aborted) throw new Error('领券请求超时')
    throw error
  } finally {
    window.clearTimeout(deadline)
  }
}

export function stored(key: string, fallback: string) {
  try { return localStorage.getItem('campaign.v1.' + key) || fallback } catch { return fallback }
}
export function remember(key: string, value: string) {
  try { localStorage.setItem('campaign.v1.' + key, value) } catch { /* Private browsing can disable storage. */ }
}
export function newSession() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, '0')).join('')
}
export function sessionFor(key: string) {
  const value = stored(key, '') || newSession()
  remember(key, value)
  return value
}
export function messageOf(error: unknown) {
  return error instanceof Error ? error.message : '请求未完成，请重试'
}
