import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RpaMvpPage } from "../src/RpaMvpPage";

describe("RPA MVP console", () => {
  afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
  it("sends Chinese username as a query parameter and displays Chinese plan creator", async () => {
    const fetcher = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://localhost");
      const path = url.pathname;
      expect(url.searchParams.get("username")).toBe("陶森");
      expect(new Headers(init?.headers).has("X-Username")).toBe(false);
      const payload = path.endsWith("/bind-codes") ? { code: "CN-CODE", expiresAt: "2026-11-03T00:00:00Z" }
        : path.endsWith("/task-plans") ? { items: [{ id: "plan-cn", name: "中文计划", createdBy: "陶森", enabled: true }] }
        : { items: [] };
      return Promise.resolve(new Response(JSON.stringify(payload), { status: 200 }));
    });
    vi.stubGlobal("fetch", fetcher);
    const { unmount } = render(<RpaMvpPage section="plans" username="陶森" />);
    await waitFor(() => expect(screen.getByText("陶森")).toBeInTheDocument());
    unmount();
    render(<RpaMvpPage section="agents" username="陶森" />);
    fireEvent.click(screen.getByRole("button", { name: "生成绑定码" }));
    await waitFor(() => expect(screen.getByText("CN-CODE")).toBeInTheDocument());
    expect(fetcher.mock.calls.some(([path, init]) => new URL(String(path), "http://localhost").pathname.endsWith("/bind-codes") && init?.method === "POST")).toBe(true);
  });

  it("shows the Chinese publisher in the process version list", async () => {
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
      const path = new URL(String(input), "http://localhost").pathname;
      const payload = path.endsWith("/versions") ? { items: [{ id: "v1", version: "1.0.0", status: "PUBLISHED", createdBy: "陶森" }] }
        : path.endsWith("/processes") ? { items: [{ id: "p1", code: "demo", name: "中文流程", enabled: true }] } : { items: [] };
      return Promise.resolve(new Response(JSON.stringify(payload), { status: 200 }));
    }));
    render(<RpaMvpPage section="processes" />);
    await waitFor(() => expect(screen.getByText("中文流程")).toBeInTheDocument());
    fireEvent.click(screen.getByText("详情"));
    await waitFor(() => expect(screen.getByText("陶森")).toBeInTheDocument());
  });

  it("uses the same Chinese username transport for package creation and version upload", async () => {
    const writes: string[] = [];
    let finishUpload: (value: Response) => void = () => {};
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://localhost");
      const path = url.pathname;
      let payload: unknown = { items: [] };
      if (path === "/api/v1/processes" && !init?.method) payload = { items: [{ id: "p1", code: "demo", name: "中文流程", enabled: true }] };
      if (path.endsWith("/routing")) payload = { policy: "SHOP_AFFINITY", config: { platform: "tmall", browserType: "chrome" }, revision: 1 };
      if (path.endsWith("/inspect")) payload = { code: "demo", name: "中文流程", version: "1.0.0", owner: "陶森", manifest: { name: "中文流程", owner: "陶森" } };
      if (path.endsWith("/with-version") || path.includes("/versions/upload")) {
        expect(url.searchParams.get("username")).toBe("陶森");
        expect(new Headers(init?.headers).has("X-Username-UTF8")).toBe(false);
        expect(init?.body).toBeInstanceOf(FormData);
        writes.push(String(input));
        if (path.endsWith("/versions/upload")) {
          return new Promise<Response>((resolve) => { finishUpload = resolve; });
        }
        payload = { process: { id: "p1" } };
      }
      return Promise.resolve(new Response(JSON.stringify(payload), { status: 200 }));
    }));
    render(<RpaMvpPage section="processes" username="陶森" />);
    await waitFor(() => expect(screen.getByText("中文流程")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "新增流程" }));
    const file = new File(["fixture"], "flow.zip", { type: "application/zip" });
    fireEvent.change(document.querySelector('input[type="file"]')!, { target: { files: [file] } });
    await waitFor(() => expect(screen.getByDisplayValue("陶森")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "创 建" }));
    await waitFor(() => expect(writes.some((path) => path.startsWith("/api/v1/processes/with-version?") && path.includes("username=%E9%99%B6%E6%A3%AE"))).toBe(true));
    fireEvent.click(screen.getByText("详情"));
    const versionInput = await screen.findByPlaceholderText("1.0.0");
    expect(await screen.findByText("任务分配策略")).toBeInTheDocument();
    expect(await screen.findByText("店铺固定分配")).toBeInTheDocument();
    fireEvent.change(versionInput, { target: { value: "2.0.0" } });
    const upload = versionInput.closest("form")!.querySelector('input[type="file"]')!;
    fireEvent.change(upload, { target: { files: [file] } });
    const submit = screen.getByRole("button", { name: "上传并发布" });
    fireEvent.click(submit);
    await waitFor(() => expect(writes.some((path) => path.startsWith("/api/v1/processes/p1/versions/upload?") && path.includes("version=2.0.0") && path.includes("username=%E9%99%B6%E6%A3%AE"))).toBe(true));
    expect(screen.getByText("任务分配策略")).toBeInTheDocument();
    expect(submit).toBeDisabled();
    await act(async () => { fireEvent.submit(versionInput.closest("form")!); });
    expect(writes.filter((path) => path.includes("/versions/upload"))).toHaveLength(1);
    await act(async () => { finishUpload(new Response(JSON.stringify({ id: "v2" }), { status: 201 })); });
    await waitFor(() => expect(submit).toBeEnabled());
  });
  it("shows process, plan, execution and agent tabs", async () => {
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
      const path = new URL(String(input), "http://localhost").pathname;
      const payload = path.includes("/processes") ? { items: [{ id: "p1", code: "demo", name: "Demo", enabled: true }] } : { items: [] };
      return Promise.resolve(new Response(JSON.stringify(payload), { status: 200, headers: { "Content-Type": "application/json" } }));
    }));
    render(<RpaMvpPage />);
    await waitFor(() => expect(screen.getByText("Demo")).toBeInTheDocument());
    expect(screen.getByText("流程与版本")).toBeInTheDocument();
    expect(screen.getByText("计划")).toBeInTheDocument();
    expect(screen.queryByText("执行记录")).not.toBeInTheDocument();
    expect(screen.getByText("机器人列表")).toBeInTheDocument();
  });

  it("supports the three RPA sections with section-specific headings", async () => {
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
      const path = new URL(String(input), "http://localhost").pathname;
      const payload = path.includes("/processes") ? { items: [] } : { items: [] };
      return Promise.resolve(new Response(JSON.stringify(payload), { status: 200, headers: { "Content-Type": "application/json" } }));
    }));
    const { unmount } = render(<RpaMvpPage section="plans" />);
    await waitFor(() => expect(screen.getByText("任务计划")).toBeInTheDocument());
    expect(screen.getByText("计划总数")).toBeInTheDocument();
    unmount();
    render(<RpaMvpPage section="agents" />);
    await waitFor(() => expect(screen.getByText("机器人管理")).toBeInTheDocument());
    expect(screen.getByText("在线机器人")).toBeInTheDocument();
  });

  it("refreshes the Agent list and online count while the Agent page is open", async () => {
    vi.useFakeTimers();
    const fetcher = vi.fn(() => Promise.resolve(new Response(JSON.stringify({ items: [] }), { status: 200 })));
    vi.stubGlobal('fetch', fetcher);
    const { unmount } = render(<RpaMvpPage section="agents" />);
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    expect(fetcher).toHaveBeenCalled();
    const initialCalls = fetcher.mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); await Promise.resolve(); });
    expect(fetcher.mock.calls.length).toBeGreaterThan(initialCalls);
    unmount();
    vi.useRealTimers();
  });

  it("renders an expired Agent heartbeat as offline after the next page refresh", async () => {
    vi.useFakeTimers();
    let stale = false;
    const fetcher = vi.fn((input: RequestInfo | URL) => {
      const url = new URL(String(input), "http://localhost");
      const path = url.pathname;
      const payload = path.endsWith('/agents') ? { items: [{ id: 'agent-old', name: '执行机器01', status: stale ? 'OFFLINE' : 'ONLINE', last_seen_at: '2026-11-02T08:27:45.673896Z', receive_enabled: true }] } : { items: [] };
      return Promise.resolve(new Response(JSON.stringify(payload), { status: 200 }));
    });
    vi.stubGlobal('fetch', fetcher);
    render(<RpaMvpPage section="agents" />);
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    expect(screen.getByText('在线')).toBeInTheDocument();
    stale = true;
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); await Promise.resolve(); });
    expect(screen.getByText('离线')).toBeInTheDocument();
    vi.useRealTimers();
  });

  it("shows plan execution logs with server cursor pagination in both directions", async () => {
    const logRequests: URL[] = [];
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
      const url = new URL(String(input), "http://localhost");
      const path = url.pathname;
      let payload: unknown = { items: [] };
      if (path === "/api/v1/task-plans") payload = { items: [{ id: "p1", name: "日志分页计划", triggerType: "IMMEDIATE", enabled: true, processVersion: "0.1.0", executionTime: "2026-10-30T00:00:00Z" }] };
      if (path === "/api/v1/executions") payload = { items: [{ id: "e1", planId: "p1", processVersionId: "version-id", status: "RUNNING" }] };
      if (path === "/api/v1/executions/e1") payload = { id: "e1", processVersionId: "v1", status: "RUNNING" };
      if (path.includes("/logs")) {
        logRequests.push(url);
        payload = url.searchParams.get("afterSeq") === "1"
        ? { items: [{ seq: 2, logSource: "PROCESS", level: "INFO", event: "second", message: "第二条", eventTime: "2026-10-30T00:00:02Z" }], nextCursor: 2, hasMore: false }
        : { items: [{ seq: 1, logSource: "PLATFORM", level: "INFO", event: "execution.running", message: "第一页日志", eventTime: "2026-10-30T00:00:01Z" }], nextCursor: 1, hasMore: true };
      }
      return Promise.resolve(new Response(JSON.stringify(payload), { status: 200, headers: { "Content-Type": "application/json" } }));
    }));
    render(<RpaMvpPage section="plans" />);
    await waitFor(() => expect(screen.getByText("日志分页计划")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "详情和日志" }));
    await waitFor(() => expect(screen.getByText("第一页日志")).toBeInTheDocument());
    expect(logRequests[0].searchParams.get("limit")).toBe("10");
    expect(screen.getByRole("tab", { name: "执行日志", selected: true })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "输出结果" }));
    expect(screen.getByText("暂无业务结果，请查看状态和日志")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "执行日志" }));
    expect(document.querySelector(".ant-modal .ant-pagination-prev button")).toBeDisabled();
    fireEvent.click(document.querySelector(".ant-modal .ant-pagination-item-2 a")!);
    await waitFor(() => expect(screen.getByText("第二条")).toBeInTheDocument());
    expect(document.querySelector(".ant-modal .ant-pagination-item-2")).toHaveClass("ant-pagination-item-active");
    fireEvent.click(document.querySelector(".ant-modal .ant-pagination-item-1 a")!);
    await waitFor(() => expect(logRequests.at(-1)?.searchParams.get("afterSeq")).toBe("0"));
    await waitFor(() => expect(screen.getByText("第一页日志")).toBeInTheDocument());
    fireEvent.mouseDown(screen.getAllByRole("combobox").at(-1)!);
    fireEvent.click(await screen.findByText("30 条/页"));
    await waitFor(() => expect(logRequests.at(-1)?.searchParams.get("limit")).toBe("30"));
    expect(logRequests.at(-1)?.searchParams.get("afterSeq")).toBe("0");
    expect(document.querySelector(".ant-modal .ant-pagination-item-1")).toHaveClass("ant-pagination-item-active");
  });

  it("shows the latest execution state on its plan and opens its logs from the plan row", async () => {
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
      const path = new URL(String(input), "http://localhost").pathname;
      let payload: unknown = { items: [] };
      if (path === "/api/v1/task-plans") payload = { items: [{ id: "plan-1", name: "Excel 商品任务", triggerType: "IMMEDIATE", enabled: true, processVersionId: "version-id", processVersion: "0.1.0", executionTime: "2026-11-13T01:00:00Z" }] };
      if (path === "/api/v1/executions") payload = { items: [{ id: "exec-1", planId: "plan-1", processVersionId: "v1", status: "QUEUED", createdAt: "2026-11-13T01:00:00Z" }] };
      if (path === "/api/v1/executions/exec-1") payload = { id: "exec-1", planId: "plan-1", processVersionId: "v1", status: "QUEUED", agentId: "agent-1", agentName: "执行机器01", inputSnapshot: { excelPath: "rpa-file://file-1" }, outputSnapshot: { message: "x".repeat(2000) } };
      if (path.endsWith("/logs")) payload = { items: [{ seq: 1, logSource: "PLATFORM", level: "INFO", event: "process.started", message: "流程 Python 子进程已启动", eventTime: "2026-11-13T01:00:01Z" }], nextCursor: 1, hasMore: false };
      return Promise.resolve(new Response(JSON.stringify(payload), { status: 200, headers: { "Content-Type": "application/json" } }));
    }));
    render(<RpaMvpPage section="plans" />);
    await waitFor(() => expect(screen.getAllByText("待运行").length).toBeGreaterThan(0));
    expect(screen.getByText("0.1.0")).toBeInTheDocument();
    expect(screen.getByText("2026/11/13 09:00:00")).toBeInTheDocument();
    expect(screen.queryByText("version-id")).not.toBeInTheDocument();
    expect(screen.queryByText("Cron")).not.toBeInTheDocument();
    expect(screen.queryByText("原定时间")).not.toBeInTheDocument();
    expect(screen.queryByText("下次触发")).not.toBeInTheDocument();
    expect(screen.queryByText("最近执行")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "详情和日志" }));
    await waitFor(() => expect(screen.getByText("流程 Python 子进程已启动")).toBeInTheDocument());
    expect(screen.getByText("执行机器01 (agent-1)")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "输入参数" }));
    expect(screen.getByText(/rpa-file:\/\/file-1/)).toHaveClass("execution-json");
    fireEvent.click(screen.getByRole("tab", { name: "输出结果" }));
    expect(screen.getByText(/x{2000}/)).toHaveClass("execution-json");
  });

  it("refreshes the plan execution status while the task-plan view is open", async () => {
    vi.useFakeTimers();
    let executionStatus = "QUEUED";
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
      const path = new URL(String(input), "http://localhost").pathname;
      const payload = path === "/api/v1/task-plans"
        ? { items: [{ id: "plan-refresh", name: "自动刷新计划", triggerType: "IMMEDIATE", enabled: true }] }
        : path === "/api/v1/executions"
          ? { items: [{ id: "exec-refresh", planId: "plan-refresh", processVersionId: "v1", status: executionStatus, createdAt: "2026-11-13T01:00:00Z" }] }
          : { items: [] };
      return Promise.resolve(new Response(JSON.stringify(payload), { status: 200, headers: { "Content-Type": "application/json" } }));
    }));
    const { unmount } = render(<RpaMvpPage section="plans" />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getAllByText("待运行").length).toBeGreaterThan(0);
    executionStatus = "RUNNING";
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(screen.getAllByText("运行中").length).toBeGreaterThan(0);
    unmount();
    vi.useRealTimers();
  });

  it.each(["2026-11-02T07:33:59", "2026-11-02T07:33:59Z", "2026-11-02T15:33:59+08:00"])("shows bind expiry in Shanghai time for API timestamp %s", async (expiresAt) => {
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => Promise.resolve(new Response(JSON.stringify(
      new URL(String(input), "http://localhost").pathname.endsWith("/bind-codes") ? { code: "TEST-CODE", expiresAt } : { items: [] }
    ), { status: 200, headers: { "Content-Type": "application/json" } }))));
    render(<RpaMvpPage section="agents" />);
    fireEvent.click(screen.getByRole("button", { name: "生成绑定码" }));
    await waitFor(() => expect(screen.getByText("过期时间（北京时间）：2026/11/2 15:33:59")).toBeInTheDocument());
    expect(screen.getByText("请在桌面 Agent 中使用此一次性绑定码。")).toBeInTheDocument();
  });

});
