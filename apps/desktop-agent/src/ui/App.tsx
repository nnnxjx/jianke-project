import { useCallback, useEffect, useRef, useState } from 'react';
import { listen } from '@tauri-apps/api/event';
import { invoke } from '@tauri-apps/api/core';
import { Activity, CircleStop, FileText, FolderOpen, Gauge, History, LoaderCircle, Pause, Play, RefreshCw, Settings, ShieldCheck, Trash2, ArrowLeft, X } from 'lucide-react';
import agentIcon from './assets/rpa-agent-icon.png';

type AgentStatus = {
  bindingStatus: string; serviceStatus: string; agentStatus: string; executionStatus: string;
  agentId?: string | null; name?: string; centerUrl?: string; receiveEnabled: boolean; autoStartEnabled: boolean; lastError?: string | null;
  currentExecution?: { id: string; processName: string; version: string; startedAt: string; progress?: number } | null;
};
type HistoryItem = { id: string; planId?: string | null; planName?: string | null; processVersionId?: string; status: string; createdAt?: string; startedAt?: string | null; finishedAt?: string | null; exitCode?: number | null; errorCode?: string | null; errorMessage?: string | null; inputSnapshot?: Record<string, unknown> | null; outputSnapshot?: Record<string, unknown> | null };
type AgentLog = { seq: number; eventTime?: string; logSource?: string; level: string; event?: string; message: string; fields?: Record<string, unknown> };

const initial: AgentStatus = { bindingStatus: 'UNBOUND', serviceStatus: 'RUNNING', agentStatus: 'OFFLINE', executionStatus: 'IDLE', receiveEnabled: true, autoStartEnabled: false };

export default function App() {
  const [status, setStatus] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [tab, setTab] = useState<'overview' | 'tasks' | 'history' | 'settings'>('overview');
  const [historyItems, setHistoryItems] = useState<HistoryItem[]>([]);
  const [historyBusy, setHistoryBusy] = useState(false);
  const [selectedHistory, setSelectedHistory] = useState<HistoryItem | null>(null);
  const [historyLogs, setHistoryLogs] = useState<AgentLog[]>([]);
  const [historyLogCursor, setHistoryLogCursor] = useState(0);
  const [historyLogsMore, setHistoryLogsMore] = useState(false);
  const [logsBusy, setLogsBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const noticeTimer = useRef<number | undefined>(undefined);
  const [centerUrl, setCenterUrl] = useState('');
  const [bindCode, setBindCode] = useState('');
  const [agentName, setAgentName] = useState('');
  const [editingDevice, setEditingDevice] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!editingDevice) {
      setCenterUrl(status.centerUrl ?? '');
      setAgentName(status.name ?? '');
    }
  }, [status.centerUrl, status.name, editingDevice]);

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
  const loadHistory = async () => {
    setHistoryBusy(true);
    try { setHistoryItems(await invoke<HistoryItem[]>('get_agent_history')); }
    catch (e) { setError(String(e)); }
    finally { setHistoryBusy(false); }
  };
  const openHistory = async (item: HistoryItem) => {
    setSelectedHistory(item); setHistoryLogs([]); setHistoryLogCursor(0); setHistoryLogsMore(false); setLogsBusy(true); setError('');
    try {
      const result = await invoke<{ items?: AgentLog[]; nextCursor?: number; hasMore?: boolean }>('get_execution_logs', { executionId: item.id, afterSeq: 0 });
      setHistoryLogs(result.items ?? []);
      setHistoryLogCursor(result.nextCursor ?? 0);
      setHistoryLogsMore(Boolean(result.hasMore));
    } catch (e) { setError(String(e)); }
    finally { setLogsBusy(false); }
  };
  const loadMoreHistoryLogs = async () => {
    if (!selectedHistory || !historyLogsMore || logsBusy) return;
    setLogsBusy(true);
    try {
      const result = await invoke<{ items?: AgentLog[]; nextCursor?: number; hasMore?: boolean }>('get_execution_logs', { executionId: selectedHistory.id, afterSeq: historyLogCursor });
      setHistoryLogs(current => [...current, ...(result.items ?? [])]);
      setHistoryLogCursor(result.nextCursor ?? historyLogCursor);
      setHistoryLogsMore(Boolean(result.hasMore));
    } catch (e) { setError(String(e)); }
    finally { setLogsBusy(false); }
  };
  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 3000);
    const unlisten = listen<AgentStatus>('agent-status', e => setStatus(e.payload));
    return () => { window.clearInterval(timer); window.clearTimeout(noticeTimer.current); void unlisten.then(fn => fn()); };
  }, []);
  useEffect(() => {
    if (tab !== 'history') return;
    void loadHistory();
    const timer = window.setInterval(() => void loadHistory(), 10000);
    return () => window.clearInterval(timer);
  }, [tab]);
  useEffect(() => {
    if (!selectedHistory) return;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setSelectedHistory(null);
    };
    window.addEventListener('keydown', closeOnEscape);
    return () => window.removeEventListener('keydown', closeOnEscape);
  }, [selectedHistory]);

  const perform = async (command: string, args?: Record<string, unknown>) => {
    setBusy(true); setError('');
    try { await invoke(command, args); await refresh(); } catch (e) { showNotice(String(e), true); }
    finally { setBusy(false); }
  };

  const online = status.agentStatus === 'ONLINE';
  const task = status.currentExecution;
  const revoked = status.bindingStatus === 'REVOKED';
  const taskActive = !!task || ['RUNNING', 'PREPARING'].includes(status.executionStatus);
  const deviceBusy = busy || !!task || status.executionStatus !== 'IDLE';
  const showBindingForm = editingDevice || revoked || status.bindingStatus === 'UNBOUND';
  const bindDevice = async () => {
    setBusy(true); setError('');
    try {
      await invoke('bind_agent', { baseUrl: centerUrl, name: agentName, code: bindCode });
      setBindCode(''); setEditingDevice(false);
      setHistoryItems([]); setSelectedHistory(null);
      await refresh();
      showNotice('设备绑定成功，设备 ID 已更新');
    } catch (e) { showNotice(bindingError(String(e)), true); }
    finally { setBusy(false); }
  };
  const cleanCache = async () => {
    setBusy(true); setError(''); setNotice('');
    try { const bytes = await invoke<number>('clean_idle_cache'); showNotice(`缓存清理完成，释放 ${formatBytes(bytes)}`); }
    catch (e) { showNotice(String(e), true); }
    finally { setBusy(false); }
  };
  return <main className="shell">
    <aside className="rail">
      <div className="brand"><img className="brand-mark-image" src={agentIcon} alt="" /><span>健客机器人</span></div>
      <nav aria-label="主导航">
        <button className={tab === 'overview' ? 'nav active' : 'nav'} onClick={() => setTab('overview')}><Gauge size={18} />运行状态</button>
        <button className={tab === 'tasks' ? 'nav active' : 'nav'} onClick={() => setTab('tasks')}><Activity size={18} />当前任务</button>
        <button className={tab === 'history' ? 'nav active' : 'nav'} onClick={() => { setTab('history'); setSelectedHistory(null); }}><History size={18} />运行历史</button>
      </nav>
      <div className="rail-foot"><span className="version-dot" />桌面机器人</div>
    </aside>
    <section className="main">
      <header className="topbar"><div><strong>{tab === 'overview' ? '运行状态' : tab === 'tasks' ? '当前任务' : tab === 'history' ? '运行历史' : '设置'}</strong><span className="subtitle">本机执行端</span></div><div className="top-actions"><span className={online ? 'connection online' : 'connection'}><i />{online ? '中心已连接' : '中心未连接'}</span><button className="icon-button" title={tab === 'settings' ? '返回运行状态' : '设置'} aria-label={tab === 'settings' ? '返回运行状态' : '设置'} onClick={() => setTab(tab === 'settings' ? 'overview' : 'settings')}>{tab === 'settings' ? <ArrowLeft size={19} /> : <Settings size={19} />}</button></div></header>
      <div className="content">
        {(error || notice) && <div className={error ? 'toast error-toast' : 'toast success-toast'} role={error ? 'alert' : 'status'}>{error || notice}</div>}
        {tab === 'overview' && <>
          <div className="section-head"><div><h1>Agent 概况</h1><p>设备与执行状态</p></div><button className="button secondary" disabled={busy} onClick={() => void refresh()}><Activity size={16} />刷新</button></div>
          <div className="summary-row">
            <div className="summary"><span>设备状态</span><strong className={online ? 'state-good' : ''}>{revoked ? '已解绑' : online ? '在线' : status.bindingStatus === 'UNBOUND' ? '未绑定' : '离线'}</strong></div>
            <div className="summary"><span>领取任务</span><strong>{status.receiveEnabled ? '已启用' : '已暂停'}</strong></div>
            <div className="summary"><span>当前执行</span><strong>{task ? '运行中' : '空闲'}</strong></div>
            <div className="summary"><span>客户端</span><strong>0.1.3</strong></div>
          </div>
          <section className="panel">
            <div className="panel-title"><h2>设备信息</h2><span className="muted">{status.agentId ? `ID ${status.agentId}` : '尚未绑定'}</span><button className="button secondary" onClick={() => setTab('settings')}>修改配置</button></div>
            <dl className="details"><div><dt>Agent 名称</dt><dd>{status.name || '未设置'}</dd></div><div><dt>服务地址</dt><dd>{status.centerUrl || '未配置'}</dd></div><div><dt>执行状态</dt><dd>{status.executionStatus === 'RUNNING' ? '运行中' : '空闲'}</dd></div><div><dt>交互会话</dt><dd><ShieldCheck size={15} />可用</dd></div></dl>
          </section>
          {revoked && <section className="notice"><span>当前机器人已解绑，请在设置中重新绑定设备。</span><button className="button secondary" onClick={() => setTab('settings')}>重新绑定</button></section>}
          {task ? <TaskPanel task={task} onCancel={() => void perform('cancel_execution', { executionId: task.id })} busy={busy} /> : <section className="empty-state"><Activity size={22} /><span>当前没有运行中的任务</span></section>}
          {status.lastError && <section className="notice"><strong>最近错误</strong><span>{status.lastError}</span></section>}
        </>}
        {tab === 'tasks' && <><div className="section-head"><div><h1>当前任务</h1><p>本机执行情况</p></div></div>{task ? <TaskPanel task={task} onCancel={() => void perform('cancel_execution', { executionId: task.id })} busy={busy} /> : <section className="empty-state"><Activity size={22} /><span>当前没有运行中的任务</span></section>}<section className="panel"><div className="panel-title"><h2>领取控制</h2><span className="muted">暂停后 Agent 仍保持心跳</span></div><div className="control-row"><div><strong>{status.receiveEnabled ? '正在接收新任务' : '已暂停接收任务'}</strong><p>不会中断当前执行</p></div><button className={status.receiveEnabled ? 'button secondary' : 'button primary'} disabled={busy} onClick={() => void perform('set_receive_enabled', { enabled: !status.receiveEnabled })}>{busy ? <LoaderCircle className="spin" size={16} /> : status.receiveEnabled ? <Pause size={16} /> : <Play size={16} />}{status.receiveEnabled ? '暂停领取' : '恢复领取'}</button></div></section></>}
        {tab === 'history' && <>
          <div className="section-head"><div><h1>运行历史</h1><p>{status.name || '当前 Agent'} · 最近 100 次执行</p></div><button className="button secondary" disabled={historyBusy} onClick={() => void loadHistory()}>{historyBusy ? <LoaderCircle className="spin" size={16} /> : <RefreshCw size={16} />}刷新</button></div>
          <section className="panel history-table-panel">
            <div className="panel-title"><h2>执行记录</h2><span className="muted">共 {historyItems.length} 条</span></div>
            {historyBusy && historyItems.length === 0 ? <div className="empty-state">正在读取运行历史</div> : historyItems.length === 0 ? <div className="empty-state"><History size={20} /><span>暂无运行历史</span></div> : <div className="history-table-scroll"><table className="history-table"><colgroup><col className="history-col-task" /><col className="history-col-status" /><col className="history-col-created" /><col className="history-col-started" /><col className="history-col-action" /></colgroup><thead><tr><th>任务</th><th>状态</th><th>创建时间</th><th>开始时间</th><th>操作</th></tr></thead><tbody>{historyItems.map(item => <tr key={item.id}><td><div className="history-table-name">{item.planName || '流程执行'}</div><code>{item.id}</code></td><td><span className={`history-status status-${item.status.toLowerCase()}`}>{executionLabel(item.status)}</span></td><td>{item.createdAt ? new Date(item.createdAt).toLocaleString('zh-CN') : '-'}</td><td>{item.startedAt ? new Date(item.startedAt).toLocaleString('zh-CN') : '-'}</td><td><button className="history-detail-button" onClick={() => void openHistory(item)}>查看详情</button></td></tr>)}</tbody></table></div>}
          </section>
          {selectedHistory && <div className="history-drawer-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) setSelectedHistory(null); }}>
            <aside className="history-drawer" role="dialog" aria-modal="true" aria-label="运行历史详情">
              <header className="history-drawer-header"><div><strong>{selectedHistory.planName || `执行 ${selectedHistory.id.slice(-8)}`}</strong><small>{selectedHistory.id}</small></div><button className="icon-button" aria-label="关闭详情" title="关闭详情" onClick={() => setSelectedHistory(null)}><X size={18} /></button></header>
              <div className="history-drawer-content">
                <dl className="history-facts"><div><dt>状态</dt><dd>{executionLabel(selectedHistory.status)}</dd></div><div><dt>退出码</dt><dd>{selectedHistory.exitCode ?? '-'}</dd></div><div><dt>开始时间</dt><dd>{selectedHistory.startedAt ? new Date(selectedHistory.startedAt).toLocaleString('zh-CN') : '-'}</dd></div><div><dt>结束时间</dt><dd>{selectedHistory.finishedAt ? new Date(selectedHistory.finishedAt).toLocaleString('zh-CN') : '-'}</dd></div><div className="history-fact-wide"><dt>错误</dt><dd>{selectedHistory.errorCode ? `${selectedHistory.errorCode}${selectedHistory.errorMessage ? `：${selectedHistory.errorMessage}` : ''}` : '-'}</dd></div><div className="history-fact-wide"><dt>输入</dt><dd><pre>{JSON.stringify(selectedHistory.inputSnapshot ?? {}, null, 2)}</pre></dd></div><div className="history-fact-wide"><dt>业务结果</dt><dd><pre>{selectedHistory.outputSnapshot ? JSON.stringify(selectedHistory.outputSnapshot, null, 2) : '-'}</pre></dd></div></dl>
                <div className="history-log-head"><strong>执行日志</strong>{logsBusy && <LoaderCircle className="spin" size={15} />}</div>
                {historyLogs.length === 0 && !logsBusy ? <div className="history-no-logs"><FileText size={18} />该执行暂无已上报日志</div> : <div className="history-log-list">{historyLogs.map(log => <div className="history-log-row" key={log.seq}><span className="history-log-time">{log.eventTime ? new Date(log.eventTime).toLocaleTimeString('zh-CN', { hour12: false }) : '-'}</span><span className="history-log-source">{log.logSource || '-'}</span><span className={`history-log-level level-${log.level.toLowerCase()}`}>{log.level}</span><span className="history-log-message" title={log.message}>{log.message}</span></div>)}</div>}
                {historyLogsMore && <button className="history-load-more" disabled={logsBusy} onClick={() => void loadMoreHistoryLogs()}>{logsBusy ? '加载中…' : '加载更多日志'}</button>}
              </div>
            </aside>
          </div>}
        </>}
        {tab === 'settings' && <>
          <div className="section-head"><div><h1>设置</h1><p>设备启动与本机维护</p></div></div>
          <section className="panel"><div className="panel-title"><h2>启动</h2></div><label className="autostart-option"><input type="checkbox" checked={status.autoStartEnabled} disabled={busy} onChange={e => void perform('set_autostart_enabled', { enabled: e.target.checked })} /><span><strong>登录时自动启动</strong><small>Windows 登录后启动 Agent；意外退出时由监护进程自动重启</small></span></label></section>
          <section className="panel form-panel">
            <div className="panel-title"><h2>设备信息</h2>{status.agentId && !showBindingForm && <button className="button secondary" disabled={deviceBusy} onClick={() => { setBindCode(''); setEditingDevice(true); }}>修改配置 / 重新绑定</button>}</div>
            {status.agentId && <dl className="details"><div><dt>设备 ID</dt><dd>{status.agentId}</dd></div>{!showBindingForm && <><div><dt>Agent 名称</dt><dd>{status.name || '未设置'}</dd></div><div><dt>服务地址</dt><dd>{status.centerUrl || '未配置'}</dd></div></>}</dl>}
            {revoked && <p className="notice">当前机器人已解绑，请在 Web 机器人管理找到原记录并生成重绑码。</p>}
            {showBindingForm ? <>
              <p className="muted">填写服务地址、名称和一次性绑定码。专用重绑码会恢复原设备 ID。</p>
              <label>中心服务地址<input disabled={busy || taskActive} value={centerUrl} onChange={e => setCenterUrl(e.target.value)} placeholder="https://rpa.example.com" /></label>
              <label>Agent 名称<input disabled={busy || taskActive} value={agentName} onChange={e => setAgentName(e.target.value)} placeholder="例如：仓库执行机 01" /></label>
              <label>一次性绑定码<input disabled={busy || taskActive} value={bindCode} onChange={e => setBindCode(e.target.value)} autoComplete="off" /></label>
              <div className="button-row"><button className="button primary" disabled={deviceBusy || !centerUrl.trim() || !agentName.trim() || !bindCode.trim()} onClick={() => void bindDevice()}>{busy && <LoaderCircle className="spin" size={16} />}{status.agentId ? '确认重新绑定' : '绑定设备'}</button>{editingDevice && !revoked && <button className="button secondary" disabled={busy} onClick={() => { setEditingDevice(false); setBindCode(''); }}>取消修改</button>}</div>
            </> : null}
            {taskActive && <p className="muted">设备正在执行任务，请等待完成后修改配置。</p>}
          </section>
          <section className="panel"><div className="panel-title"><h2>缓存</h2></div><div className="control-row"><div><strong>清理空闲缓存</strong><p>删除已下载流程包、运行环境和运行时，不影响配置与日志</p></div><button className="button secondary" disabled={busy || !!task} onClick={() => void cleanCache()}>{busy ? <LoaderCircle className="spin" size={16} /> : <Trash2 size={16} />}清理缓存</button></div></section>
          <section className="panel"><div className="panel-title"><h2>诊断</h2></div><button className="button secondary" onClick={() => void perform('open_logs_directory')}><FolderOpen size={16} />打开日志目录</button></section>
        </>}
      </div>
    </section>
  </main>;
}

function bindingError(code: string): string {
  const messages: Record<string, string> = {
    AGENT_BIND_BUSY: '设备正在领取、执行任务或绑定中，请稍后重试',
    CENTER_URL_INVALID: '中心服务地址格式不正确',
    AGENT_BIND_FIELDS_REQUIRED: '请填写 Agent 名称和一次性绑定码',
    AGENT_FINGERPRINT_CONFLICT: '此设备指纹已绑定，请在 Web 核对原机器人记录',
    BIND_CODE_INVALID: '绑定码无效或已过期，请在 Web 重新生成',
    CENTER_API_UNAVAILABLE: '中心服务连接失败，请检查地址和网络',
    CREDENTIAL_STORE_UNAVAILABLE: '设备凭据保存失败，请检查 Windows 凭据管理器',
    AGENT_BIND_RESPONSE_INVALID: '中心返回的绑定信息不完整，请重试',
    MACHINE_FINGERPRINT_UNAVAILABLE: '读取设备指纹失败，请检查本机配置目录',
  };
  return messages[code] ?? `设备绑定失败，请稍后重试（${code}）`;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function executionLabel(status: string): string {
  return ({ QUEUED: '待运行', RUNNING: '运行中', SUCCEEDED: '成功', FAILED: '失败', CANCELLED: '已取消' } as Record<string, string>)[status] ?? status;
}

function TaskPanel({ task, onCancel, busy }: { task: NonNullable<AgentStatus['currentExecution']>; onCancel: () => void; busy: boolean }) {
  return <section className="panel task-panel"><div className="panel-title"><div><h2>{task.processName}</h2><span className="muted">版本 {task.version} · 执行 ID {task.id}</span></div><span className="running"><i />运行中</span></div><div className="task-meta"><span>开始于 {new Date(task.startedAt).toLocaleString('zh-CN')}</span><span>{task.progress ?? 0}%</span></div><div className="progress"><span style={{ width: `${Math.min(100, Math.max(0, task.progress ?? 0))}%` }} /></div><button className="button danger" disabled={busy} onClick={onCancel}><CircleStop size={16} />取消执行</button></section>;
}
