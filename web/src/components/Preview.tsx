import { useState } from 'react'
import type { Scope, State } from '../domain'
import { newSession, remember, sessionFor, stored } from '../domain'
import { Activity } from './Activity'
import type { Viewer } from './Activity'
import { Icon } from './Icon'

export function Preview({ state, onTrace, onSelect }: { state: State; onSelect: (scope: Scope) => void; onTrace: (title: string, detail: string) => void }) {
  const [device, setDevice] = useState<'mobile' | 'desktop'>('mobile')
  const [viewer, setViewer] = useState<Viewer>(() => {
    const value = stored('preview-viewer', 'member')
    return ['member','guest','regular','redeemed'].includes(value) ? value as Viewer : 'member'
  })
  const [picking, setPicking] = useState(false)
  const [session, setSession] = useState(() => sessionFor('preview-session'))
  const [fault, setFault] = useState(false)
  function reset() {
    const next = newSession()
    setSession(next); remember('preview-session', next)
    onTrace('新建预览用户', '本轮操作使用新的预览身份记录。')
  }
  return <section className="preview" aria-label="活动预览">
    <div className="preview-toolbar">
      <div className="device-tabs">
        <button aria-label="手机预览" aria-pressed={device === 'mobile'} onClick={() => setDevice('mobile')}><Icon name="mobile"/></button>
        <button aria-label="桌面预览" aria-pressed={device === 'desktop'} onClick={() => setDevice('desktop')}><Icon name="desktop"/></button>
      </div>
      <div className="preview-options"><button className="pick" data-testid="pick-component" aria-pressed={picking} onClick={() => setPicking(value => !value)}><Icon name="edit" size={14}/>{picking ? '点击画布' : '点选组件'}</button><label htmlFor="identity">预览身份</label>
        <select id="identity" data-testid="preview-identity" value={viewer} onChange={e => { const next = e.target.value as Viewer; setViewer(next); remember('preview-viewer', next) }}>
          <option value="member">会员</option><option value="regular">普通用户</option><option value="guest">未登录</option><option value="redeemed">会员已领券</option>
        </select><span className="version-chip">V{state.revision}</span>
      </div>
    </div>
    <div className={'preview-canvas ' + device}><div className={'device ' + device}>
      {device === 'mobile' && <div className="phone-status" aria-hidden="true"><span>9:41</span><i/><span className="signals"><Icon name="bars" size={14}/><Icon name="wifi" size={14}/><Icon name="battery" size={16}/></span></div>}
      <div className="device-top"><span/><b>活动预览</b><span className="ellipsis" aria-hidden="true">•••</span></div>
      <div className={'screen' + (picking ? ' picking' : '')} onClickCapture={e => {
        if (!picking || !(e.target instanceof Element)) return
        const target = e.target.closest<HTMLElement>('[data-edit-scope]')
        if (!target) return
        e.preventDefault(); e.stopPropagation()
        onSelect(target.dataset.editScope as Scope); setPicking(false)
      }}><Activity key={[state.revision, viewer, session].join(':')} config={state.config} viewer={viewer} session={session} fault={fault} preview onTrace={onTrace}/></div>
      {device === 'mobile' && <div className="phone-home" aria-hidden="true"><i/></div>}
    </div></div>
    <div className="preview-footer"><label className="check"><input data-testid="fault-toggle" type="checkbox" checked={fault} onChange={e => setFault(e.target.checked)}/>模拟响应丢失</label>
      <button data-testid="new-preview-session" onClick={reset}><Icon name="reload" size={14}/>新建预览用户</button></div>
  </section>
}
