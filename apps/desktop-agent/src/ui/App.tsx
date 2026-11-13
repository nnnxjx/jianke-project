import { useCallback, useEffect, useRef, useState } from 'react';
import { listen } from '@tauri-apps/api/event';
import { invoke } from '@tauri-apps/api/core';
import { Activity, Bot, CircleStop, FolderOpen, Gauge, LoaderCircle, Pause, Play, Settings2, ShieldCheck, Trash2, ArrowLeft } from 'lucide-react';

type AgentStatus = {
  bindingStatus: string; serviceStatus: string; agentStatus: string; executionStatus: string;
  agentId?: string | null; name?: string; centerUrl?: string; receiveEnabled: boolean; autoStartEnabled: boolean; lastError?: string | null;
  currentExecution?: { id: string; processName: string; version: string; startedAt: string; progress?: number } | null;
};

const initial: AgentStatus = { bindingStatus: 'UNBOUND', serviceStatus: 'RUNNING', agentStatus: 'OFFLINE', executionStatus: 'IDLE', receiveEnabled: true, autoStartEnabled: false };

export default function App() {
  const [status, setStatus] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [tab, setTab] = useState<'overview' | 'tasks' | 'settings'>('overview');
  const [notice, setNotice] = useState('');
  const noticeTimer = useRef<number | undefined>(undefined);
  const [centerUrl, setCenterUrl] = useState('');
  const [bindCode, setBindCode] = useState('');
  const [agentName, setAgentName] = useState('');
  const [error, setError] = useState('');

  const showNotice = useCallback((message: string, isError = false) => {
    window.clearTimeout(noticeTimer.current);
    setError(isError ? message : '');
    setNotice(isError ? '' : message);
    noticeTimer.current = window.setTimeout(() => {
      setNotice('');
      setError('');
    }, 3500);
  }, []);

  const refresh = async () => { try { setStatus(await invoke<AgentStatus>('get_agent_status')); } catch (e) { setError(String(e)); } };
  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 3000);
    const unlisten = listen<AgentStatus>('agent-status', e => setStatus(e.payload));
    return () => { window.clearInterval(timer); window.clearTimeout(noticeTimer.current); void unlisten.then(fn => fn()); };
  }, []);

  const perform = async (command: string, args?: Record<string, unknown>) => {
    setBusy(true); setError('');
    try { await invoke(command, args); await refresh(); } catch (e) { showNotice(String(e), true); }
    finally { setBusy(false); }
  };

  const online = status.agentStatus === 'ONLINE';
  const task = status.currentExecution;
  const cleanCache = async () => {
    setBusy(true); setError(''); setNotice('');
    try { const bytes = await invoke<number>('clean_idle_cache'); showNotice(`缓存清理完成，释放 ${formatBytes(bytes)}`); }
    catch (e) { showNotice(String(e), true); }
    finally { setBusy(false); }
  };
  return <main className="shell">
    <aside className="rail">
      <div className="brand"><span className="brand-mark"><Bot size={21} /></span><span>RPA Agent</span></div>
      <nav aria-label="主导航">
        <button className={tab === 'overview' ? 'nav active' : 'nav'} onClick={() => setTab('overview')}><Gauge size={18} />运行状态</button>
        <button className={tab === 'tasks' ? 'nav active' : 'nav'} onClick={() => setTab('tasks')}><Activity size={18} />当前任务</button>
      </nav>
      <div className="rail-foot"><span className="version-dot" />桌面 Agent</div>
    </aside>
    <section className="main">
      <header className="topbar"><div><strong>{tab === 'overview' ? '运行状态' : tab === 'tasks' ? '当前任务' : '设置'}</strong><span className="subtitle">本机执行端</span></div><div className="top-actions"><span className={online ? 'connection online' : 'connection'}><i />{online ? '中心已连接' : '中心未连接'}</span><button className="icon-button" title={tab === 'settings' ? '返回运行状态' : '设置'} aria-label={tab === 'settings' ? '返回运行状态' : '设置'} onClick={() => setTab(tab === 'settings' ? 'overview' : 'settings')}>{tab === 'settings' ? <ArrowLeft size={19} /> : <Settings2 size={19} />}</button></div></header>
      <div className="content">
        {(error || notice) && <div className={error ? 'toast error-toast' : 'toast success-toast'} role={error ? 'alert' : 'status'}>{error || notice}</div>}
        {tab === 'overview' && <>
          <div className="section-head"><div><h1>Agent 概况</h1><p>设备与执行状态</p></div><button className="button secondary" disabled={busy} onClick={() => void refresh()}><Activity size={16} />刷新</button></div>
          <div className="summary-row">
            <div className="summary"><span>设备状态</span><strong className={online ? 'state-good' : ''}>{online ? '在线' : status.bindingStatus === 'UNBOUND' ? '未绑定' : '离线'}</strong></div>
            <div className="summary"><span>领取任务</span><strong>{status.receiveEnabled ? '已启用' : '已暂停'}</strong></div>
            <div className="summary"><span>当前执行</span><strong>{task ? '运行中' : '空闲'}</strong></div>
            <div className="summary"><span>客户端</span><strong>0.1.0</strong></div>
          </div>
          <section className="panel">
            <div className="panel-title"><h2>设备信息</h2><span className="muted">{status.agentId ? `ID ${status.agentId}` : '尚未绑定'}</span></div>
            <dl className="details"><div><dt>Agent 名称</dt><dd>{status.name || '未设置'}</dd></div><div><dt>服务地址</dt><dd>{status.centerUrl || '未配置'}</dd></div><div><dt>执行状态</dt><dd>{status.executionStatus === 'RUNNING' ? '运行中' : '空闲'}</dd></div><div><dt>交互会话</dt><dd><ShieldCheck size={15} />可用</dd></div></dl>
          </section>
          {task ? <TaskPanel task={task} onCancel={() => void perform('cancel_execution', { executionId: task.id })} busy={busy} /> : <section className="empty-state"><Activity size={22} /><span>当前没有运行中的任务</span></section>}
          {status.lastError && <section className="notice"><strong>最近错误</strong><span>{status.lastError}</span></section>}
        </>}
        {tab === 'tasks' && <><div className="section-head"><div><h1>当前任务</h1><p>本机执行情况</p></div></div>{task ? <TaskPanel task={task} onCancel={() => void perform('cancel_execution', { executionId: task.id })} busy={busy} /> : <section className="empty-state"><Activity size={22} /><span>当前没有运行中的任务</span></section>}<section className="panel"><div className="panel-title"><h2>领取控制</h2><span className="muted">暂停后 Agent 仍保持心跳</span></div><div className="control-row"><div><strong>{status.receiveEnabled ? '正在接收新任务' : '已暂停接收任务'}</strong><p>不会中断当前执行</p></div><button className={status.receiveEnabled ? 'button secondary' : 'button primary'} disabled={busy} onClick={() => void perform('set_receive_enabled', { enabled: !status.receiveEnabled })}>{busy ? <LoaderCircle className="spin" size={16} /> : status.receiveEnabled ? <Pause size={16} /> : <Play size={16} />}{status.receiveEnabled ? '暂停领取' : '恢复领取'}</button></div></section></>}
        {tab === 'settings' && <>
          <div className="section-head"><div><h1>设置</h1><p>设备启动与本机维护</p></div></div>
          <section className="panel"><div className="panel-title"><h2>启动</h2></div><label className="autostart-option"><input type="checkbox" checked={status.autoStartEnabled} disabled={busy} onChange={e => void perform('set_autostart_enabled', { enabled: e.target.checked })} /><span><strong>登录时自动启动</strong><small>Windows 登录后启动 Agent；意外退出时由监护进程自动重启</small></span></label></section>
          {status.bindingStatus === 'UNBOUND' ? <section className="panel form-panel"><div className="panel-title"><h2>绑定执行设备</h2></div><label>中心服务地址<input value={centerUrl} onChange={e => setCenterUrl(e.target.value)} placeholder="https://rpa.example.com" /></label><label>Agent 名称<input value={agentName} onChange={e => setAgentName(e.target.value)} placeholder="例如：仓库执行机 01" /></label><label>一次性绑定码<input value={bindCode} onChange={e => setBindCode(e.target.value)} /></label><button className="button primary" disabled={busy || !centerUrl || !agentName || !bindCode} onClick={() => void perform('bind_agent', { baseUrl: centerUrl, name: agentName, code: bindCode })}>{busy && <LoaderCircle className="spin" size={16} />}绑定设备</button></section> : <section className="panel"><div className="panel-title"><h2>设备信息</h2></div><dl className="details"><div><dt>Agent 名称</dt><dd>{status.name || '未设置'}</dd></div><div><dt>服务地址</dt><dd>{status.centerUrl || '未配置'}</dd></div><div><dt>设备 ID</dt><dd>{status.agentId || '未绑定'}</dd></div></dl></section>}
          <section className="panel"><div className="panel-title"><h2>缓存</h2></div><div className="control-row"><div><strong>清理空闲缓存</strong><p>删除已下载流程包、运行环境和运行时，不影响配置与日志</p></div><button className="button secondary" disabled={busy || !!task} onClick={() => void cleanCache()}>{busy ? <LoaderCircle className="spin" size={16} /> : <Trash2 size={16} />}清理缓存</button></div></section>
          <section className="panel"><div className="panel-title"><h2>诊断</h2></div><button className="button secondary" onClick={() => void perform('open_logs_directory')}><FolderOpen size={16} />打开日志目录</button></section>
        </>}
      </div>
    </section>
  </main>;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function TaskPanel({ task, onCancel, busy }: { task: NonNullable<AgentStatus['currentExecution']>; onCancel: () => void; busy: boolean }) {
  return <section className="panel task-panel"><div className="panel-title"><div><h2>{task.processName}</h2><span className="muted">版本 {task.version} · 执行 ID {task.id}</span></div><span className="running"><i />运行中</span></div><div className="task-meta"><span>开始于 {new Date(task.startedAt).toLocaleString('zh-CN')}</span><span>{task.progress ?? 0}%</span></div><div className="progress"><span style={{ width: `${Math.min(100, Math.max(0, task.progress ?? 0))}%` }} /></div><button className="button danger" disabled={busy} onClick={onCancel}><CircleStop size={16} />取消执行</button></section>;
}
