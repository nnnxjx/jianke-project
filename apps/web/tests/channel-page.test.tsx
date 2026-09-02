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
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({}),
    }));
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    window.history.pushState({}, "", "/");
  });

  it("renders queue list fields", () => {
    renderPage();
    expect(screen.getByRole("heading", { name: "队列管理" })).toBeInTheDocument();
    expect(screen.getByText("拼多多验证码")).toBeInTheDocument();
    expect(screen.getByText("queue-pdd")).toBeInTheDocument();
    expect(screen.getAllByText("待消费").length).toBeGreaterThan(0);
    expect(screen.getAllByText("已消费").length).toBeGreaterThan(0);
  });

  it("opens queue detail in a modal with message list", () => {
    renderPage();
    fireEvent.click(screen.getAllByRole("button", { name: "详情" })[0]);
    expect(screen.getByText("队列详情：拼多多验证码")).toBeInTheDocument();
    expect(screen.getByText("消息列表")).toBeInTheDocument();
    expect(screen.getByText("暂无消息")).toBeInTheDocument();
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
});
