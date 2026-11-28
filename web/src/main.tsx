import { useCallback, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { api, ApiError, messageOf, remember, stored, sessionFor } from './domain'
import type { Config, Identity, Scope, State, View } from './domain'
import { Icon } from './components/Icon'
import { Activity } from './components/Activity'
import type { Trace } from './components/Activity'
import { Editor } from './components/Editor'
import type { Mutate } from './components/Editor'
import { History, Reviews } from './components/Reviews'
import { Preview } from './components/Preview'
import './style.css'

function Brand() {
  return <div className="brand"><img src="/mark.svg" alt=""/><strong>场序</strong><i>/</i><span>活动工作室</span></div>
}

function Live() {
  const [state, setState] = useState<{ revision: number; config: Config } | null>(null)
  const [error, setError] = useState('')
  const [session] = useState(() => sessionFor('live-session'))
  const [identity, setIdentity] = useState<Identity>(() => {
    const value = stored('live-identity', 'member')
    return value === 'guest' || value === 'regular' ? value : 'member'
  })
  useEffect(() => { api<{revision: number; config: Config}>('/api/live').then(setState).catch(reason => setError(messageOf(reason))) }, [])
  return <main className="live"><header className="live-top"><Brand/><label>演示身份 <select data-testid="live-identity" value={identity} onChange={e => { const next = e.target.value as Identity; setIdentity(next); remember('live-identity', next) }}>
    <option value="member">会员</option><option value="regular">普通用户</option><option value="guest">未登录</option>
  </select></label></header>
    {error ? <p className="notice error" role="alert">{error} <a href="/">返回工作台</a></p> :
    state ? <div className="live-page"><Activity key={identity + state.revision} preview={false} config={state.config} viewer={identity} session={session}/></div> : <p className="notice">正在读取活动…</p>}
  </main>
}

function Studio() {
  const [state, setState] = useState<State | null>(null)
  const [scope, setScope] = useState<Scope>('')
  const [view, setView] = useState<View>('editor')
  const [busy, setBusy] = useState(false)
  const saving = useRef(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [traces, setTraces] = useState<Trace[]>(() => {
    try { const history = JSON.parse(stored('trace', '[]')); return Array.isArray(history) ? history : [] } catch { return [] }
  })
  const onTrace = useCallback((title: string, detail: string) => {
    const entry = { title, detail, time: new Date().toISOString() }
    setTraces(previous => [entry, ...previous].slice(0, 40))
  }, [])
  useEffect(() => { remember('trace', JSON.stringify(traces)) }, [traces])
  function refresh() {
    setError('')
    api<State>('/api/state').then(setState).catch(reason => setError(messageOf(reason)))
  }
  useEffect(() => { refresh() }, [])
  const mutate: Mutate = async (url, body, method = 'POST') => {
    if (saving.current) return false
    saving.current = true; setBusy(true); setError(''); setNotice('')
    try {
      const data = await api<State>(url, method, body)
      setState(data)
      setNotice(url.endsWith('/publish') ? 'V' + data.published + ' 已发布' : '草稿已保存 · V' + data.revision)
      return true
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 409) {
        try { setState(await api<State>('/api/state')) } catch { /* Keep the previous draft visible. */ }
      }
      setError(messageOf(reason)); return false
    } finally { saving.current = false; setBusy(false) }
  }
  return <div className="studio"><header className="mast"><Brand/><nav aria-label="工作区">
    <button data-testid="tab-editor" aria-current={view === 'editor' ? 'page' : undefined} onClick={() => setView('editor')}>工作台</button>
    <button data-testid="tab-replay" aria-current={view === 'replay' ? 'page' : undefined} onClick={() => setView('replay')}>验收回放</button></nav>
    <div className="header-actions"><button className={'version-button ' + (view === 'history' ? 'selected' : '')} data-testid="tab-history" onClick={() => setView(view === 'history' ? 'editor' : 'history')}>版本 <Icon name="down" size={15}/></button>
    <button className="primary" data-testid="publish" disabled={!state || busy || state.published === state.revision} onClick={() => state && mutate('/api/publish', { revision: state.revision })}>{state?.published !== null && state?.published === state?.revision && state ? '本版已发布' : '发布活动'}</button>
    </div></header>
    {!state ? <div role="status" className="notice">{error || '正在加载工作台…'} {error && <button onClick={refresh}>重新加载</button>}</div> :
      <main className="workspace"><div className="editor-pane"><div className="editor-inner">
        {error && <p className="alert error" role="alert">{error}<button className="icon-button" aria-label="关闭错误" onClick={() => setError('')}><Icon name="close" size={14}/></button></p>}
        {(notice || state.published !== null) && <div className="status-line" role="status">{notice || '已发布 V' + state.published}{state.published !== null && <a data-testid="live-link" href="/live" target="_blank" rel="noreferrer">打开活动 <Icon name="send" size={12}/></a>}</div>}
        {view === 'editor' && <Editor state={state} busy={busy} mutate={mutate} scope={scope} setScope={setScope}/>}
        {view === 'history' && <History state={state} busy={busy} mutate={mutate}/>}
        {view === 'replay' && <Reviews state={state} busy={busy} mutate={mutate} traces={traces}/>}
      </div></div><Preview state={state} onTrace={onTrace} onSelect={selected => {
          setScope(selected); setView('editor')
          requestAnimationFrame(() => document.querySelector<HTMLTextAreaElement>('[data-testid="prompt"]')?.focus())
        }}/></main>}
  </div>
}

createRoot(document.getElementById('root')!).render(location.pathname.replace(/\/$/, '') === '/live' ? <Live/> : <Studio/>)
