import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { RpaMvpPage } from '../src/RpaMvpPage';

function setup(excelUpload = false) {
  const writes: Record<string, unknown>[] = [];
  vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), 'http://localhost').pathname;
    let payload: unknown = { items: [] };
    if (path === '/api/v1/processes') payload = { items: [
      { id: 'p1', code: 'pdd', name: '上架流程', enabled: true },
      { id: 'p2', code: 'disabled', name: '停用流程', enabled: false },
    ] };
    if (path === '/api/v1/agents') payload = { items: [{ id: 'a1', name: '执行机器01', status: 'ONLINE', receive_enabled: true }] };
    if (path.endsWith('/versions')) payload = { items: [
      { id: 'v-retired', version: '3.0.0', status: 'RETIRED', parameterSchema: {} },
      { id: 'v1', version: '2.0.0', status: 'PUBLISHED', parameterSchema: {
        type: 'object', required: ['excelPath'], properties: {
          excelPath: { type: 'string', ...(excelUpload ? { format: 'excel' } : {}), title: 'Excel 文件路径', minLength: 1, description: '执行机器上的文件路径' },
          limit: { type: 'integer', title: '处理条数', minimum: 1, default: 5 },
          mode: { type: 'string', enum: ['validate', 'publish'], default: 'validate' },
        },
      } },
    ] };
    if (path === '/api/v1/task-plans' && init?.method === 'POST') {
      writes.push(JSON.parse(String(init.body)));
      payload = { id: 'plan1', processVersionId: 'v1', executionId: 'e1' };
    }
    if (path === '/api/v1/task-input-files' && init?.method === 'POST') {
      expect(init.body).toBeInstanceOf(FormData);
      expect(new Headers(init.headers).has('Content-Type')).toBe(false);
      expect((init.body as FormData).get('parameterName')).toBe('excelPath');
      payload = { id: 'F'.repeat(26), reference: 'rpa-file://' + 'F'.repeat(26), fileName: '商品.xlsx' };
    }
    return Promise.resolve(new Response(JSON.stringify(payload), { status: 200 }));
  }));
  return writes;
}

describe('create task from a process', () => {
  afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

  it('uploads typed Excel input and sends its file reference instead of a browser file path', async () => {
    const writes = setup(true);
    render(<RpaMvpPage section="processes" />);
    const row = (await screen.findByText('上架流程')).closest('tr')!;
    fireEvent.click(within(row).getByRole('button', { name: '创建任务' }));
    const input = await screen.findByLabelText('Excel 文件路径：选择 Excel');
    expect(screen.getByLabelText('上传 Excel')).toBeChecked();
    expect(screen.getByRole('button', { name: /选择 Excel 文件/ })).toBeInTheDocument();
    expect(screen.getByText('类型：Excel 文件')).toBeInTheDocument();
    fireEvent.change(input, { target: { files: [new File(['fixture'], '商品.xlsx')] } });
    await screen.findByText('商品.xlsx');
    fireEvent.mouseDown(screen.getByLabelText('执行 Agent'));
    fireEvent.click(await screen.findByText('执行机器01'));
    fireEvent.click(screen.getByRole('button', { name: '创 建' }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(screen.queryByLabelText('处理条数')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('模式')).not.toBeInTheDocument();
    expect(writes[0]).toMatchObject({ parameters: { excelPath: 'rpa-file://' + 'F'.repeat(26) } });
    expect(writes[0].parameters).not.toHaveProperty('limit');
    expect(writes[0].parameters).toHaveProperty('mode', 'publish');
    expect(writes[0].browser).not.toHaveProperty('automationMode');
  });

  it('removes an unbound uploaded file when the task dialog is cancelled', async () => {
    setup(true);
    render(<RpaMvpPage section="processes" />);
    const row = (await screen.findByText('上架流程')).closest('tr')!;
    fireEvent.click(within(row).getByRole('button', { name: '创建任务' }));
    const input = await screen.findByLabelText('Excel 文件路径：选择 Excel');
    fireEvent.change(input, { target: { files: [new File(['fixture'], '商品.xlsx')] } });
    await screen.findByText('商品.xlsx');
    fireEvent.click(screen.getByRole('button', { name: '取 消' }));
    await waitFor(() => expect(vi.mocked(fetch).mock.calls.some(([path, init]) =>
      new URL(String(path), 'http://localhost').pathname === '/api/v1/task-input-files/' + 'F'.repeat(26) &&
      new URL(String(path), 'http://localhost').searchParams.get('username') === 'web-user' && init?.method === 'DELETE')).toBe(true));
  });

  it('rejects a non-Excel selection before making an upload request', async () => {
    setup(true);
    render(<RpaMvpPage section="processes" />);
    const row = (await screen.findByText('上架流程')).closest('tr')!;
    fireEvent.click(within(row).getByRole('button', { name: '创建任务' }));
    const input = await screen.findByLabelText('Excel 文件路径：选择 Excel');
    fireEvent.change(input, { target: { files: [new File(['text'], 'file.txt')] } });
    await screen.findAllByText('请选择 .xlsx 或 .xls Excel 文件');
    expect(vi.mocked(fetch).mock.calls.some(([path]) => new URL(String(path), 'http://localhost').pathname === '/api/v1/task-input-files')).toBe(false);
  });

  it('opens from the process, highlights required inputs and sends a validated one-time task', async () => {
    const writes = setup();
    render(<RpaMvpPage section="processes" />);
    const row = (await screen.findByText('上架流程')).closest('tr')!;
    fireEvent.click(within(row).getByRole('button', { name: '创建任务' }));
    await screen.findByText('绑定版本：2.0.0');
    expect(screen.getByText('当前流程：pdd - 上架流程')).toBeInTheDocument();
    expect(screen.queryByLabelText('流程')).not.toBeInTheDocument();
    expect(screen.queryByText('disabled - 停用流程')).not.toBeInTheDocument();
    expect(screen.getByText('必填参数：excelPath')).toBeInTheDocument();
    const excel = screen.getByLabelText('Excel 文件路径');
    expect(screen.getByText('执行机器上的文件路径')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '创 建' }));
    await screen.findByText('请填写 Excel 文件路径');
    expect(writes).toHaveLength(0);
    fireEvent.change(excel, { target: { value: 'D:/data.xlsx' } });
    fireEvent.mouseDown(screen.getByLabelText('执行 Agent'));
    fireEvent.click(await screen.findByText('执行机器01'));
    fireEvent.click(screen.getByRole('button', { name: '创 建' }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ processId: 'p1', expectedVersionId: 'v1', triggerType: 'IMMEDIATE',
      parameters: { excelPath: 'D:/data.xlsx' } });
    expect(writes[0].browser).not.toHaveProperty('automationMode');
    expect(within((screen.getByText('停用流程')).closest('tr')!).getByRole('button', { name: '创建任务' })).toBeDisabled();
  });

  it('offers a specific time for a one-time task and requires Cron for a recurring task', async () => {
    const writes = setup();
    render(<RpaMvpPage section="processes" />);
    const row = (await screen.findByText('上架流程')).closest('tr')!;
    fireEvent.click(within(row).getByRole('button', { name: '创建任务' }));
    await screen.findByLabelText('Excel 文件路径');
    fireEvent.change(screen.getByLabelText('Excel 文件路径'), { target: { value: 'D:/data.xlsx' } });
    fireEvent.mouseDown(screen.getByLabelText('执行 Agent'));
    fireEvent.click(await screen.findByText('执行机器01'));
    fireEvent.click(screen.getByLabelText('指定时间执行一次'));
    expect(await screen.findByLabelText('执行时间（北京时间）')).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByLabelText('Cron 表达式')).not.toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: '创 建' }));
    await screen.findByText('请选择执行时间');
    expect(writes).toHaveLength(0);
    fireEvent.click(screen.getByLabelText('周期任务（Cron）'));
    await waitFor(() => expect(screen.queryByLabelText('执行时间（北京时间）')).not.toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: '创 建' }));
    await screen.findByText('请输入 Cron 表达式');
    fireEvent.change(screen.getByLabelText('Cron 表达式'), { target: { value: '0 9 * * *' } });
    fireEvent.click(screen.getByRole('button', { name: '创 建' }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ triggerType: 'CRON', cronExpression: '0 9 * * *', scheduledAt: null });
  });

  it('converts a chosen Beijing time to an explicit +08:00 one-time request', async () => {
    const writes = setup();
    render(<RpaMvpPage section="processes" />);
    const row = (await screen.findByText('上架流程')).closest('tr')!;
    fireEvent.click(within(row).getByRole('button', { name: '创建任务' }));
    await screen.findByLabelText('Excel 文件路径');
    fireEvent.change(screen.getByLabelText('Excel 文件路径'), { target: { value: 'D:/a.xlsx' } });
    fireEvent.mouseDown(screen.getByLabelText('执行 Agent'));
    fireEvent.click(await screen.findByText('执行机器01'));
    fireEvent.click(screen.getByLabelText('指定时间执行一次'));
    const input = await screen.findByLabelText('执行时间（北京时间）');
    fireEvent.mouseDown(input);
    fireEvent.change(input, { target: { value: '2027-11-04 09:00:00' } });
    fireEvent.keyDown(input, { key: 'Enter', code: 'Enter' });
    fireEvent.blur(input);
    fireEvent.click(screen.getByRole('button', { name: '创 建' }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ triggerType: 'SCHEDULED', scheduledAt: '2027-11-04T09:00:00+08:00', cronExpression: null });
  });

  it('also opens from the task-plan header', async () => {
    setup();
    render(<RpaMvpPage section="plans" />);
    await screen.findByText('任务计划');
    fireEvent.click(screen.getByRole('button', { name: '新增任务' }));
    expect(screen.getByRole('dialog', { name: '创建任务' })).toBeInTheDocument();
    expect(screen.getByLabelText('流程')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '创 建' })).toBeDisabled();
  });
});
