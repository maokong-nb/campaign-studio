import { useState } from 'react'
import type { FormEvent } from 'react'
import type { Block, Config, Scope, State } from '../domain'
import { blockNames } from '../domain'
import { Icon } from './Icon'

export type Mutate = (url: string, body: object, method?: 'POST' | 'PUT') => Promise<boolean>
const descriptions: Record<Block, string> = {
  hero: '活动标题与主题文案', coupon: '优惠金额、库存及领取规则', products: '从商品目录读取名称与价格'
}
const targetBlock = (scope: Scope): Block | '' => scope === 'claimLabel' || scope === 'claimedLabel' ? 'coupon' : scope

function localDateTime(iso: string) {
  if (!iso) return ''
  const date = new Date(iso)
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
}

function Inspector({ block, source, busy, save, close }: { block: Block; source: Config; busy: boolean; save: (value: Config) => Promise<boolean>; close: () => void }) {
  const [config, setConfig] = useState(source)
  function change<K extends keyof Config>(key: K, value: Config[K]) {
    setConfig(prev => ({ ...prev, [key]: value }))
  }
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (await save(config)) close()
  }
  return <form className="inspector" onSubmit={submit}>
    <div className="section-heading"><h3>{blockNames[block]}设置</h3><button className="icon-button" type="button" aria-label="关闭组件设置" onClick={close}><Icon name="close" size={15}/></button></div>
    {block === 'hero' && <>
      <label>活动标题<input value={config.title} required maxLength={120} onChange={e => change('title', e.target.value)} /></label>
      <label>副标题<input value={config.subtitle} maxLength={500} onChange={e => change('subtitle', e.target.value)} /></label>
    </>}
    {block === 'coupon' && <>
      <div className="split"><label>满额（元）<input type="number" min="0" max="100000000" step="0.01" required value={config.threshold} onChange={e => change('threshold', e.target.valueAsNumber || 0)} /></label>
        <label>减免（元）<input type="number" min="0.01" step="0.01" max={config.threshold || 100000000} required value={config.discount} onChange={e => change('discount', e.target.valueAsNumber || 0)} /></label></div>
      <label>总库存<input type="number" min="0" max="10000000" step="1" required value={config.stock} onChange={e => change('stock', e.target.valueAsNumber || 0)} /></label>
      <label>开始时间（本机时区）<input type="datetime-local" value={localDateTime(config.startsAt)} onChange={e => change('startsAt', e.target.value ? new Date(e.target.value).toISOString() : '')}/></label>
      <label>领取前按钮<input required maxLength={36} value={config.claimLabel} onChange={e => change('claimLabel', e.target.value)} /></label>
      <label>领取后按钮<input required maxLength={36} value={config.claimedLabel} onChange={e => change('claimedLabel', e.target.value)} /></label>
      <label className="check"><input type="checkbox" checked={config.membersOnly} onChange={e => change('membersOnly', e.target.checked)}/>仅限会员领取</label>
    </>}
    {block === 'products' ? <p>商品列表直接读取已接入的商品目录。用下方按钮可以调整它在活动页中的位置。</p> :
      <button data-testid="save-edit" className="primary" disabled={busy}>保存组件</button>}
  </form>
}

export function Editor({ state, busy, mutate, scope, setScope }: { state: State; busy: boolean; mutate: Mutate; scope: Scope; setScope: (value: Scope) => void }) {
  const [prompt, setPrompt] = useState('')
  const expanded = targetBlock(scope)
  const latest = state.versions[0]
  async function generate(e: FormEvent) {
    e.preventDefault()
    if (await mutate('/api/generate', { revision: state.revision, prompt: prompt.trim(), selected: scope || null })) setPrompt('')
  }
  function selectBlock(block: Block) {
    const next = expanded === block ? '' : block
    setScope(next)
  }
  function save(config: Config, note: string) {
    return mutate('/api/draft', { revision: state.revision, config, note }, 'PUT')
  }
  function move(index: number, delta: number) {
    const blocks = [...state.config.blocks]
    const target = index + delta
    if (target < 0 || target >= blocks.length) return
    ;[blocks[index], blocks[target]] = [blocks[target], blocks[index]]
    void save({ ...state.config, blocks }, '调整组件顺序：' + blocks.map(b => blockNames[b]).join(' / '))
  }
  return <>
    <div className="intro"><h1>创建电商活动</h1><p>用自然语言搭建页面，组合组件并实时预览。</p></div>
    <section className="section"><div className="section-heading"><h2>活动需求</h2>
      <select aria-label="指令作用范围" data-testid="select-scope" value={scope} onChange={e => { const next = e.target.value as Scope; setScope(next) }}>
        <option value="">整个活动</option><option value="hero">活动头图</option><option value="coupon">领券组件</option><option value="products">商品列表</option><option value="claimLabel">领取前按钮</option><option value="claimedLabel">领取后按钮</option>
      </select></div>
      <form onSubmit={generate}>
        <textarea aria-label="活动需求" data-testid="prompt" value={prompt} maxLength={1000} rows={3} placeholder="把优惠券改成满 300 减 50，库存 600 张" onChange={e => setPrompt(e.target.value)} />
        <div className="prompt-actions"><span className="count">{prompt.length} / 1000</span>
          <button data-testid="generate" className="primary" disabled={!prompt.trim() || busy}><Icon name="spark" size={15}/>生成修改</button></div>
      </form>
      {latest && <div className="last-change"><span>最近修改</span><p>{latest.note}</p></div>}
    </section>
    <section className="section"><div className="section-heading"><h2>活动组件</h2><span className="muted">按页面顺序排列</span></div>
      <div className="component-list">{state.config.blocks.map((block, i) => <div key={block}>
        <button className={'component ' + (expanded === block ? 'active' : '')} data-testid={'block-' + block} onClick={() => selectBlock(block)} aria-expanded={expanded === block}>
          <Icon name={block} size={25}/><span><b>{blockNames[block]}</b><small>{descriptions[block]}</small></span><Icon name="chevron" size={15}/>
        </button>
        {expanded === block && <div className="settings">
          <Inspector key={block + ':' + state.revision} block={block} source={state.config} busy={busy} save={c => save(c, '手动编辑' + blockNames[block])} close={() => { setScope('') }}/>
          <div className="order"><button disabled={busy || i === 0} onClick={() => move(i, -1)}><Icon name="up" size={14}/>上移</button>
            <button disabled={busy || i === state.config.blocks.length - 1} onClick={() => move(i, 1)}><Icon name="down" size={14}/>下移</button></div>
        </div>}
      </div>)}</div>
    </section>
  </>
}
