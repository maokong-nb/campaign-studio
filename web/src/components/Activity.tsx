import { useEffect, useRef, useState } from 'react'
import { api, ApiError, identityNames, messageOf } from '../domain'
import type { Claim, Config, Identity } from '../domain'
import { Icon } from './Icon'

export type Viewer = Identity | 'redeemed'
export interface Trace { time: string; title: string; detail: string }
interface Product { id: string; name: string; price: number; category: string }
interface Props {
  config: Config; preview: boolean; viewer: Viewer; session: string; fault?: boolean
  onTrace?: (title: string, detail: string) => void
}

function Catalog() {
  const [items, setItems] = useState<Product[]>([])
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let active = true
    api<Product[]>('/api/products').then(data => { if (active) setItems(data) })
      .catch(reason => { if (active) setError(messageOf(reason)) })
    return () => { active = false }
  }, [attempt])
  return <section data-edit-scope="products" className="catalog" id="catalog" tabIndex={-1}>
    <h3>精选商品 <Icon name="products" size={17} /></h3>
    {error ? <button onClick={() => { setError(''); setAttempt(a => a + 1) }}>重新加载商品</button> :
      <ul>{items.map(item => <li key={item.id}><div><strong>{item.name}</strong><small>{item.category}</small></div><span>¥{item.price.toFixed(2)}</span></li>)}</ul>}
  </section>
}

export function Activity({ config, viewer, session, preview, fault = false, onTrace }: Props) {
  const identity = viewer === 'redeemed' ? 'member' : viewer
  const endpoint = preview ? '/api/preview/claim' : '/api/claim'
  const payload = { identity, session: viewer === 'redeemed' ? session + '-seed' : session }
  const query = endpoint + '?' + new URLSearchParams(payload)
  const [record, setRecord] = useState<Claim | null>(null)
  const [busy, setBusy] = useState(true)
  const [status, setStatus] = useState('')
  const [loadAttempt, setLoadAttempt] = useState(0)
  const [now, setNow] = useState(Date.now)
  const banner = useRef<HTMLElement>(null)
  const submitting = useRef(false)
  const alive = useRef(true)
  const trace = useRef(onTrace)
  trace.current = onTrace
  const start = config.startsAt ? new Date(config.startsAt).getTime() : 0
  const upcoming = now < start
  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])
  useEffect(() => {
    if (!upcoming) return
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [upcoming])
  useEffect(() => {
    let active = true
    setBusy(true)
    const load = async () => {
      let result = await api<Claim>(query)
      if (preview && viewer === 'redeemed' && !result.claimed) {
        result = await api<Claim>(endpoint, 'POST', { identity: 'member', session: session + '-seed' })
      }
      if (active) { setRecord(result); setStatus(result.claimed ? '已恢复领取记录' : '') }
    }
    load().catch(reason => { if (active) setStatus(messageOf(reason)) })
      .finally(() => { if (active) setBusy(false) })
    return () => { active = false }
  }, [query, viewer, preview, endpoint, session, loadAttempt])
  async function claim() {
    if (!record || submitting.current) return
    if (record.claimed) {
      const catalog = banner.current?.querySelector<HTMLElement>('.catalog')
      if (catalog) { catalog.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); catalog.focus({ preventScroll: true }) }
      return
    }
    submitting.current = true
    setBusy(true); setStatus('正在领取…')
    trace.current?.('提交领取请求', 'POST ' + endpoint + ' · ' + identityNames[identity])
    let injected = false
    try {
      const result = await api<Claim>(endpoint, 'POST', payload)
      if (!alive.current) return
      if (fault && preview) {
        injected = true
        trace.current?.('模拟响应丢失', '服务端已返回成功。故障开关在客户端丢弃了本次响应。')
        throw new Error('接口响应超时')
      }
      setRecord(result); setStatus('领取成功')
      trace.current?.('领取成功', '结余 ' + result.remaining + ' 张')
    } catch (reason) {
      if (!alive.current) return
      if (reason instanceof ApiError && reason.status < 500 && reason.status !== 408) {
        setStatus(reason.message); trace.current?.('业务校验', reason.message)
      } else if (config.recoverTimeout) {
        setStatus('正在确认领取结果…')
        try {
          const result = await api<Claim>(query)
          if (!alive.current) return
          setRecord(result)
          setStatus(result.claimed ? '已核对服务端记录，领取成功' : '已核对服务端记录，尚未领取')
          trace.current?.('查询结果并恢复', 'GET ' + endpoint + ' → claimed=' + result.claimed + '，剩余 ' + result.remaining + ' 张')
        } catch (error) {
          if (alive.current) setStatus('暂时无法核对，可刷新重查：' + messageOf(error))
        }
      } else {
        setStatus(injected ? '响应超时，请刷新核对领取结果' : messageOf(reason))
        trace.current?.('页面未确认领取', '此版本没有超时回查分支，页面保留原领取状态。')
      }
    } finally {
      if (alive.current) { submitting.current = false; setBusy(false) }
    }
  }
  const action = record?.claimed ? (config.blocks.includes('products') ? config.claimedLabel : '已领取') :
    upcoming ? '活动尚未开始' : viewer === 'guest' ? '请先登录' :
      config.membersOnly && viewer === 'regular' ? '仅限会员领取' : record?.remaining === 0 ? '优惠券已领完' : config.claimLabel
  const disabled = busy || !record || (!record.claimed && (upcoming || record.remaining === 0 || identity === 'guest' || (identity === 'regular' && config.membersOnly))) ||
    (record.claimed && !config.blocks.includes('products'))
  return <article className="activity" ref={banner}>
    {config.blocks.map(block => {
      if (block === 'hero') return <section key={block} data-edit-scope="hero" className="poster-head">
        <h2 className={config.title.length > 8 ? 'long' : ''}>{config.title}</h2>
        <p>{config.subtitle}</p>
      </section>
      if (block === 'products') return <Catalog key={block}/>
      return <section key={block} data-edit-scope="coupon" className="offer">
        <div className="ticket"><strong><small>¥</small>{config.discount}</strong><div><b>优惠券</b><span>{config.threshold ? '满 ' + config.threshold + ' 可用' : '无门槛使用'}</span></div></div>
        <div className="coupon-word" aria-hidden="true">COUPON</div>
        <button className="claim" data-edit-scope={record?.claimed ? "claimedLabel" : "claimLabel"} data-testid="claim" disabled={disabled} onClick={claim}>
          {busy ? (record ? '正在处理…' : '加载中…') : action} <Icon name="chevron" size={16}/>
        </button>
        <p className="terms">{config.membersOnly ? '会员专享' : '登录即可领取'} · 每人限领一张{record ? ' · 余 ' + record.remaining + ' 张' : ''}</p>
        {upcoming && <p className="terms">{new Date(start).toLocaleString('zh-CN', { hour12: false })} 开始</p>}
        <p role="status" className="claim-feedback" data-testid="preview-status">{status}</p>
        {!record && !busy && <button className="tiny" onClick={() => setLoadAttempt(v => v + 1)}>重新查询</button>}
      </section>
    })}
  </article>
}
