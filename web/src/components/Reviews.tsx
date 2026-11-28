import { useEffect, useState } from 'react'
import { api, messageOf } from '../domain'
import type { Report, State } from '../domain'
import type { Mutate } from './Editor'
import type { Trace } from './Activity'
import { Icon } from './Icon'

export function History({ state, busy, mutate }: { state: State; busy: boolean; mutate: Mutate }) {
  return <><div className="intro"><h1>版本记录</h1><p>选择旧版本，恢复为一份新的草稿。</p></div>
    <ol className="history-list">{state.versions.map(v => <li key={v.revision}>
      <div><strong>V{v.revision}</strong>{v.revision === state.revision && <span>当前草稿</span>}{v.revision === state.published && <span>已发布</span>}</div>
      <p>{v.note}</p>{v.revision !== state.revision && <button disabled={busy} onClick={() => mutate('/api/restore', { revision: state.revision, target: v.revision })}><Icon name="history" size={14}/>恢复此版本</button>}
    </li>)}</ol>
  </>
}

interface BrowserRun { revision: number; status: 'passed' | 'failed' | 'inconclusive'; steps: Report['steps']; observedAt: string }
function Steps({ steps }: { steps: Report['steps'] }) {
  return <ol className="steps">{steps.map((step, i) => <li key={i}><b>{step.title}</b><p>{step.detail}</p></li>)}</ol>
}
export function Reviews({ state, busy, mutate, traces }: { state: State; busy: boolean; mutate: Mutate; traces: Trace[] }) {
  const [report, setReport] = useState<Report | null>(null)
  const [run, setRun] = useState<BrowserRun | null>(null)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    Promise.all([api<Report | null>('/api/agent/report'), api<BrowserRun | null>('/api/agent/browser-run')]).then(([r, b]) => {
      if (active) { setReport(r); setRun(b) }
    }).catch(reason => { if (active) setError(messageOf(reason)) })
    return () => { active = false }
  }, [state.revision])
  async function improve() {
    if (!(await mutate('/api/agent/evolve', { revision: state.revision }))) return
    try { setReport(await api<Report | null>('/api/agent/report')) }
    catch (reason) { setError(messageOf(reason)) }
  }
  async function browserRun() {
    setRunning(true); setError('')
    try { setRun(await api<BrowserRun>('/api/agent/browser-run', 'POST', { revision: state.revision })) }
    catch (reason) { setError(messageOf(reason)) } finally { setRunning(false) }
  }
  return <><div className="intro"><h1>验收回放</h1><p>用实际领券流程检查页面，再离线评估策略改动。</p></div>
    {error && <p role="alert" className="error">{error}</p>}
    <section className="section"><div className="section-heading"><h2>浏览器验收</h2></div>
      <p className="help">使用独立的会员预览身份，在响应丢失后核对页面状态与领取记录。</p>
      <button data-testid="browser-run" className="primary" disabled={busy || running} onClick={browserRun}><Icon name="play" size={14}/>{running ? '正在验收…' : '运行浏览器验收'}</button>
      {run && <div className="result"><b>V{run.revision} · {{ passed: '通过', failed: '未通过', inconclusive: '未能判定' }[run.status]}</b><Steps steps={run.steps}/></div>}
    </section>
    <section className="section"><div className="section-heading"><h2>策略评估</h2></div>
      <p className="help">读取开发轨迹，筛选改进策略，并用独立任务检验改动。</p>
      <button className="primary" data-testid="evolve" disabled={busy || running} onClick={improve}><Icon name="spark" size={14}/>改进策略</button>
      {report && report.total > 0 && <div className="result"><div className="scores"><div><span>原策略通过</span><b>{report.before}<small> / {report.total}</small></b></div><div><span>新策略通过</span><b>{report.after}<small> / {report.total}</small></b></div></div>{report.comparison && <div className="comparison">
        <h3>同一起点的排序器比较</h3><dl>
        <div><dt>起始生成器</dt><dd>{report.comparison.baseline} / {report.comparison.total}</dd></div>
        <div><dt>旧排序器</dt><dd>{report.comparison.oldImprover} / {report.comparison.total}</dd></div>
        <div><dt>新排序器</dt><dd>{report.comparison.newImprover} / {report.comparison.total}</dd></div>
        <div><dt>每个分支的候选预算</dt><dd>{report.comparison.budgetPerBranch} 次</dd></div>
        <div><dt>额外校准</dt><dd>{report.comparison.calibrationTrials} 次</dd></div></dl>
        <p>{report.comparison.protocol}</p>
      </div>}<Steps steps={report.steps}/></div>}
    </section>
    <section className="section"><h2>本机操作记录</h2>
      {traces.length ? <ol className="steps">{traces.slice(0, 15).map((entry, i) => <li key={entry.time + i}><small>{new Date(entry.time).toLocaleTimeString('zh-CN', { hour12: false })}</small><b>{entry.title}</b><p>{entry.detail}</p></li>)}</ol> :
        <p className="help">在右侧预览领取一次优惠券，这里将显示请求和结果。</p>}
    </section>
  </>
}
