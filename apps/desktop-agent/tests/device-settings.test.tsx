import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import App from '../src/ui/App';

const { invoke, listen } = vi.hoisted(() => ({ invoke: vi.fn(), listen: vi.fn() }));
vi.mock('@tauri-apps/api/core', () => ({ invoke }));
vi.mock('@tauri-apps/api/event', () => ({ listen }));

let status: Record<string, unknown>;
beforeEach(() => {
  status = { bindingStatus: 'BOUND', agentId: 'old-id', name: '旧设备', centerUrl: 'https://old.example.com', agentStatus: 'ONLINE', executionStatus: 'IDLE', receiveEnabled: true, autoStartEnabled: false };
  listen.mockResolvedValue(() => {});
  invoke.mockReset().mockImplementation(async (command: string) => {
    if (command === 'get_agent_status') return { ...status };
    if (command === 'bind_agent') status = { ...status, agentId: 'new-id', name: '新设备', centerUrl: 'https://new.example.com', bindingStatus: 'BOUND' };
  });
});
afterEach(cleanup);

async function openSettings() {
  render(<App />);
  await screen.findByText('ID old-id');
  fireEvent.click(screen.getByRole('button', { name: '设置' }));
}

it('allows an already bound device to edit config and replace the old ID with a new binding', async () => {
  await openSettings();
  fireEvent.click(screen.getByRole('button', { name: '修改配置 / 重新绑定' }));
  expect((screen.getByLabelText('中心服务地址') as HTMLInputElement).value).toBe('https://old.example.com');
  fireEvent.change(screen.getByLabelText('中心服务地址'), { target: { value: 'https://new.example.com' } });
  fireEvent.change(screen.getByLabelText('Agent 名称'), { target: { value: '新设备' } });
  fireEvent.change(screen.getByLabelText('一次性绑定码'), { target: { value: 'NEW-CODE' } });
  fireEvent.click(screen.getByRole('button', { name: '确认重新绑定' }));
  await waitFor(() => expect(invoke).toHaveBeenCalledWith('bind_agent', { baseUrl: 'https://new.example.com', name: '新设备', code: 'NEW-CODE' }));
  await screen.findByText('new-id');
  expect(screen.queryByText('old-id')).toBeNull();
  expect(screen.queryByLabelText('一次性绑定码')).toBeNull();
});

it('opens recovery when the center has revoked the current binding', async () => {
  status.bindingStatus = 'REVOKED'; status.agentStatus = 'OFFLINE';
  await openSettings();
  expect(screen.getAllByText(/已撤销/).length).toBeGreaterThan(0);
  expect(screen.getByLabelText('一次性绑定码')).toBeTruthy();
});

it('preserves the form and old identity after a failed bind and lets the user cancel', async () => {
  await openSettings();
  fireEvent.click(screen.getByRole('button', { name: '修改配置 / 重新绑定' }));
  fireEvent.change(screen.getByLabelText('一次性绑定码'), { target: { value: 'BAD-CODE' } });
  invoke.mockRejectedValueOnce('BIND_CODE_INVALID');
  fireEvent.click(screen.getByRole('button', { name: '确认重新绑定' }));
  await screen.findByRole('alert');
  expect(screen.getByText('old-id')).toBeTruthy();
  expect((screen.getByLabelText('一次性绑定码') as HTMLInputElement).value).toBe('BAD-CODE');
  fireEvent.click(screen.getByRole('button', { name: '取消修改' }));
  expect(screen.queryByLabelText('一次性绑定码')).toBeNull();
});

it('blocks changing identity while a task is being claimed', async () => {
  status.executionStatus = 'CLAIMING';
  await openSettings();
  expect((screen.getByRole('button', { name: '修改配置 / 重新绑定' }) as HTMLButtonElement).disabled).toBe(true);
});

it('keeps unsaved input when a status event refreshes the device', async () => {
  await openSettings();
  fireEvent.click(screen.getByRole('button', { name: '修改配置 / 重新绑定' }));
  fireEvent.change(screen.getByLabelText('Agent 名称'), { target: { value: '未保存名称' } });
  const callback = listen.mock.calls.at(-1)?.[1];
  act(() => callback({ payload: { ...status } }));
  expect((screen.getByLabelText('Agent 名称') as HTMLInputElement).value).toBe('未保存名称');
});

it('keeps settings content and draft inputs stable during empty queue polling', async () => {
  await openSettings();
  fireEvent.click(screen.getByRole('button', { name: '修改配置 / 重新绑定' }));
  const input = screen.getByLabelText('Agent 名称') as HTMLInputElement;
  fireEvent.change(input, { target: { value: '未保存名称' } });
  const callback = listen.mock.calls.at(-1)?.[1];
  const panel = input.closest('section')!;
  const before = panel.textContent;
  for (const executionStatus of ['CLAIMING', 'IDLE', 'CLAIMING', 'IDLE']) {
    act(() => callback({ payload: { ...status, executionStatus } }));
    expect(panel.textContent).toBe(before);
    expect(input.disabled).toBe(false);
    expect(input.value).toBe('未保存名称');
  }
});

it('continues protecting device configuration while a real task is running', async () => {
  await openSettings();
  fireEvent.click(screen.getByRole('button', { name: '修改配置 / 重新绑定' }));
  const callback = listen.mock.calls.at(-1)?.[1];
  act(() => callback({ payload: { ...status, executionStatus: 'RUNNING' } }));
  expect((screen.getByLabelText('Agent 名称') as HTMLInputElement).disabled).toBe(true);
  expect((screen.getByRole('button', { name: '确认重新绑定' }) as HTMLButtonElement).disabled).toBe(true);
  expect(screen.getByText('设备正在执行任务，请等待完成后修改配置。')).toBeTruthy();
});
