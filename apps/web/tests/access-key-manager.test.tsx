import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AccessKeyManager } from "../src/AccessKeyManager";


describe("AK/SK 管理", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("lists access keys and generates a secret once", async () => {
    const item = {
      credentialId: "cred-1",
      name: "Android 设备",
      accessKey: "ak-example",
      remark: "生产设备",
      enabled: true,
      deviceCount: 2,
      createdAt: "2026-08-31T00:00:00Z",
      updatedAt: "2026-08-31T00:00:00Z",
      lastUsedAt: null,
    };
    const fetchMock = vi.fn()
      .mockResolvedValueOnce({ ok: true, json: async () => ({ items: [item] }) })
      .mockResolvedValueOnce({ ok: true, json: async () => ({ ...item, accessKey: "ak-new", secretKey: "sk-new" }) })
      .mockResolvedValueOnce({ ok: true, json: async () => ({ items: [item] }) });
    vi.stubGlobal("fetch", fetchMock);

    render(<AccessKeyManager />);
    expect(await screen.findByText("ak-example")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "生成 AK/SK" }));
    fireEvent.change(screen.getByPlaceholderText("例如：生产环境 API 接入"), { target: { value: "新接入方" } });
    fireEvent.click(within(screen.getByRole("dialog", { name: "生成 AK/SK" })).getByRole("button", { name: /生\s*成/ }));

    await waitFor(() => expect(screen.getByText("sk-new")).toBeInTheDocument());
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/access-keys", expect.objectContaining({ method: "POST" }));
  });
});
