import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RpaMvpPage } from "../src/RpaMvpPage";

describe("robot identity after rebinding", () => {
  afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

  const setup = () => {
    const fetcher = vi.fn((input: RequestInfo | URL, _init?: RequestInit) => {
      const path = new URL(String(input), "http://localhost").pathname;
      const payload = path === "/api/v1/agents" ? { items: [
        { id: "new-device-id", name: "执行机器01", status: "ONLINE", receive_enabled: true },
        { id: "old-device-id", name: "执行机器01", status: "REVOKED", receive_enabled: false },
        { id: "paused-device-id", name: "暂停的机器", status: "OFFLINE", receive_enabled: false },
      ] } : path.endsWith("/bind-codes") ? { code: "RECOVERYCODE", expiresAt: "2026-12-15T01:30:00Z" } : { items: [] };
      return Promise.resolve(new Response(JSON.stringify(payload), { status: 200 }));
    });
    vi.stubGlobal("fetch", fetcher);
    render(<RpaMvpPage section="agents" />);
    return fetcher;
  };

  it("distinguishes the old revoked identity from the online identity with the same name", async () => {
    setup();
    const active = (await screen.findByText("new-device-id")).closest("tr")!;
    const revoked = screen.getByText("old-device-id").closest("tr")!;
    expect(within(active).getByText("执行机器01")).toBeInTheDocument();
    expect(within(revoked).getByText("执行机器01")).toBeInTheDocument();
    expect(within(active).getByText("在线")).toBeInTheDocument();
    expect(within(revoked).getByText("已解绑")).toBeInTheDocument();
    expect(within(revoked).getByText("不可领取")).toBeInTheDocument();
    expect(within(revoked).getByRole("button", { name: "重新绑定" })).toBeInTheDocument();
    expect(within(revoked).getByRole("button", { name: "删除" })).toBeInTheDocument();
    expect(within(revoked).queryByRole("button", { name: "恢复领取" })).not.toBeInTheDocument();
    expect(within(revoked).queryByRole("button", { name: "解绑" })).not.toBeInTheDocument();
  });

  it("keeps pause and resume controls on active identities and targets their exact device IDs", async () => {
    const fetcher = setup();
    const active = (await screen.findAllByText("执行机器01"))[0].closest("tr")!;
    fireEvent.click(within(active).getByRole("button", { name: "暂停领取" }));
    const paused = screen.getByText("暂停的机器").closest("tr")!;
    fireEvent.click(within(paused).getByRole("button", { name: "恢复领取" }));
    const writes = fetcher.mock.calls.map(([input]) => new URL(String(input), "http://localhost").pathname);
    expect(writes).toContain("/api/v1/agents/new-device-id/pause-receive");
    expect(writes).toContain("/api/v1/agents/paused-device-id/resume-receive");
    expect(writes.some((path) => path.startsWith("/api/v1/agents/old-device-id/"))).toBe(false);
  });
  it("issues a targeted binding code and confirms deletion of the selected row", async () => {
    const fetcher = setup();
    const row = (await screen.findByText("old-device-id")).closest("tr")!;
    fireEvent.click(within(row).getByRole("button", { name: "重新绑定" }));
    expect(await screen.findByText("RECOVERYCODE")).toBeInTheDocument();
    const issuance = fetcher.mock.calls.find(([input]) => String(input).includes("/bind-codes"));
    expect(JSON.parse(String(issuance?.[1]?.body))).toEqual({ targetAgentId: "old-device-id" });
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: /^关\s*闭$/ }));

    fireEvent.click(within(row).getByRole("button", { name: "删除" }));
    const confirmation = await screen.findByText("删除这台机器人？");
    const popover = confirmation.closest(".ant-popconfirm")!;
    fireEvent.click(within(popover as HTMLElement).getByRole("button", { name: /^删\s*除$/ }));
    expect(fetcher.mock.calls.some(([input, init]) => String(input).includes("/agents/old-device-id?") &&
      init?.method === "DELETE")).toBe(true);
  });
});
