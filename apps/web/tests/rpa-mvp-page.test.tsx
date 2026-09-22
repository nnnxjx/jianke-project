import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { RpaMvpPage } from "../src/RpaMvpPage";

describe("RPA MVP console", () => {
  it("shows process, plan, execution and agent tabs", async () => {
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
      const path = String(input);
      const payload = path.includes("/processes") ? { items: [{ id: "p1", code: "demo", name: "Demo", enabled: true }] } : { items: [] };
      return Promise.resolve(new Response(JSON.stringify(payload), { status: 200, headers: { "Content-Type": "application/json" } }));
    }));
    render(<RpaMvpPage />);
    await waitFor(() => expect(screen.getByText("Demo")).toBeInTheDocument());
    expect(screen.getByText("流程与版本")).toBeInTheDocument();
    expect(screen.getByText("计划")).toBeInTheDocument();
    expect(screen.getByText("执行记录")).toBeInTheDocument();
    expect(screen.getByText("Agent 机器")).toBeInTheDocument();
  });

  it("supports the four menu sections with section-specific headings", async () => {
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
      const path = String(input);
      const payload = path.includes("/processes") ? { items: [] } : { items: [] };
      return Promise.resolve(new Response(JSON.stringify(payload), { status: 200, headers: { "Content-Type": "application/json" } }));
    }));
    const { unmount } = render(<RpaMvpPage section="plans" />);
    await waitFor(() => expect(screen.getByText("任务计划")).toBeInTheDocument());
    expect(screen.getByText("计划总数")).toBeInTheDocument();
    unmount();
    render(<RpaMvpPage section="agents" />);
    await waitFor(() => expect(screen.getByText("Agent 管理")).toBeInTheDocument());
    expect(screen.getByText("在线 Agent")).toBeInTheDocument();
  });

});
