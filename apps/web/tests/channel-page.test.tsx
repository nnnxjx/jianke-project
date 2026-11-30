import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup } from "@testing-library/react";
import { BrowserRouter } from "react-router-dom";
import { ChannelPage } from "../src/ChannelPage";

function renderPage(path = "/queues") {
  window.history.pushState({}, "", path);
  return render(<BrowserRouter><ChannelPage /></BrowserRouter>);
}

describe("队列管理", () => {
  const queueItems = [
    { queueId: "queue-pdd", queueName: "拼多多验证码", pendingCount: 12, consumedCount: 238, consumeOrder: "FIFO", messageTtlMinutes: 5, remark: "生产登录验证码", createdAt: "2026-07-12" },
    { queueId: "queue-jd", queueName: "京东验证码", pendingCount: 4, consumedCount: 164, consumeOrder: "FIFO", messageTtlMinutes: 10, remark: "", createdAt: "2026-07-15" },
  ];

  const channelItems = [
    { channelId: "ch-pdd-1", phoneNumber: "+8613800138000", queueId: "queue-pdd", senderPattern: "拼多多", keywordPatterns: ["验证码"], ttlSeconds: 600, deviceId: "device-1" },
  ];

  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn((input: string) => Promise.resolve({
      ok: true,
      status: 200,
      json: async () => input.includes("/messages") ? { items: [], total: 0 } : input.includes("/channels") ? { items: channelItems } : { items: queueItems },
    })));
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    window.history.pushState({}, "", "/");
  });

  it("renders queue list fields after the API response", async () => {
    renderPage();
    expect(screen.getByRole("heading", { name: "队列管理" })).toBeInTheDocument();
    expect(await screen.findByText("拼多多验证码")).toBeInTheDocument();
    expect(screen.getByText("queue-pdd")).toBeInTheDocument();
    expect(screen.getAllByText("待消费").length).toBeGreaterThan(0);
    expect(screen.getAllByText("已消费").length).toBeGreaterThan(0);
  });

  it("shows loading while the queue API is pending", async () => {
    let resolveRequest: (value: unknown) => void = () => undefined;
    vi.stubGlobal("fetch", vi.fn(() => new Promise((resolve) => { resolveRequest = resolve; })));
    renderPage();
    await waitFor(() => expect(document.querySelector(".queue-table .ant-spin-spinning")).toBeTruthy());
    resolveRequest({ ok: true, status: 200, json: async () => ({ items: queueItems }) });
    expect(await screen.findByText("拼多多验证码")).toBeInTheDocument();
  });

  it("opens queue detail in a modal with message list", async () => {
    renderPage();
    fireEvent.click((await screen.findAllByRole("button", { name: "详情" }))[0]);
    expect(screen.getByText("队列详情：拼多多验证码")).toBeInTheDocument();
    expect(screen.getByText("消息列表")).toBeInTheDocument();
    expect(screen.getByText("暂无消息")).toBeInTheDocument();
  });

  it("resets available messages from the queue detail", async () => {
    const calls: Array<{ url: string; method?: string }> = [];
    vi.stubGlobal("fetch", vi.fn((input: string, init?: RequestInit) => {
      calls.push({ url: input, method: init?.method });
      const body = input.includes("/messages/reset")
        ? { queueId: "queue-pdd", resetCount: 3 }
        : input.includes("/messages")
          ? { items: [], total: 0 }
          : input.includes("/channels")
            ? { items: channelItems }
            : { items: queueItems };
      return Promise.resolve({ ok: true, status: 200, json: async () => body });
    }));
    renderPage();
    fireEvent.click((await screen.findAllByRole("button", { name: "详情" }))[0]);
    const resetButton = await screen.findByRole("button", { name: "重置未消费消息" });
    expect(resetButton).toBeEnabled();
    fireEvent.click(resetButton);
    fireEvent.click(await screen.findByRole("button", { name: "确认重置" }));
    await waitFor(() => expect(calls.some((call) => call.url.includes("/queues/queue-pdd/messages/reset") && call.method === "POST")).toBe(true));
    expect(await screen.findByText("已重置 3 条未消费消息")).toBeInTheDocument();
  }, 60000);

  it("disables the reset button when the queue has nothing pending", async () => {
    vi.stubGlobal("fetch", vi.fn((input: string) => Promise.resolve({
      ok: true,
      status: 200,
      json: async () => input.includes("/messages") ? { items: [], total: 0 } : input.includes("/channels") ? { items: channelItems } : { items: [{ ...queueItems[0], pendingCount: 0 }] },
    })));
    renderPage();
    fireEvent.click((await screen.findAllByRole("button", { name: "详情" }))[0]);
    expect(await screen.findByRole("button", { name: "重置未消费消息" })).toBeDisabled();
  });

  it("shows associated channels with phone and device in queue detail", async () => {
    renderPage();
    fireEvent.click((await screen.findAllByRole("button", { name: "详情" }))[0]);
    expect(await screen.findByText("关联通道")).toBeInTheDocument();
    expect(await screen.findByText("ch-pdd-1")).toBeInTheDocument();
    expect(screen.getByText("+8613800138000")).toBeInTheDocument();
    expect(screen.getByText("device-1")).toBeInTheDocument();
  });

  it("creates a queue with message ttl configuration", async () => {
    renderPage();
    fireEvent.click(screen.getByRole("button", { name: "新增队列" }));
    const nameInput = await screen.findByPlaceholderText("例如：拼多多验证码");
    fireEvent.change(nameInput, { target: { value: "临时队列" } });
    fireEvent.submit(nameInput.closest("form")!);
    await waitFor(() => expect(screen.getByText("临时队列")).toBeInTheDocument());
  });

  it("validates duplicate queue names before submit", async () => {
    renderPage();
    fireEvent.click(screen.getByRole("button", { name: "新增队列" }));
    const nameInput = await screen.findByPlaceholderText("例如：拼多多验证码");
    fireEvent.change(nameInput, { target: { value: "拼多多验证码" } });
    fireEvent.submit(nameInput.closest("form")!);
    await waitFor(() => expect(screen.getByText("队列名称已存在")).toBeInTheDocument());
  });

  it("uses real routes for navigation between queue and AK/SK management", async () => {
    renderPage();
    fireEvent.click(screen.getByText("AK/SK 管理"));
    expect(await screen.findByRole("heading", { name: "AK/SK 管理" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "生成 AK/SK" })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/access-keys");

    fireEvent.click(screen.getByText("队列管理"));
    expect(await screen.findByRole("heading", { name: "队列管理" })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/queues");
  });

  it("opens the AK/SK page directly with the queue management layout", async () => {
    renderPage("/access-keys");
    expect(await screen.findByRole("heading", { name: "AK/SK 管理" })).toBeInTheDocument();
    expect(screen.getByText("全部凭证")).toBeInTheDocument();
    expect(screen.getByText("已启用凭证")).toBeInTheDocument();
    expect(screen.getByText("关联客户端")).toBeInTheDocument();
    expect(document.querySelector(".table-card .access-key-table")).toBeInTheDocument();
  });

  it("hides the execution-record menu and redirects its legacy route to task plans", async () => {
    renderPage("/executions");
    expect(await screen.findByRole("heading", { name: "任务计划" })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: "执行记录" })).not.toBeInTheDocument();
    expect(window.location.pathname).toBe("/task-plans");
  });
});
