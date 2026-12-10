import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ClientDownloadsPage } from "../src/ClientDownloadsPage";

describe("client downloads page", () => {
  afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

  it("describes and links the latest Android APK and Windows installers", async () => {
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
      const path = new URL(String(input), "http://localhost").pathname;
      const payload = path.includes("android-otp")
        ? { version: "0.3.1", package: { fileName: "jk-message-0.3.1.apk", sizeBytes: 2 * 1024 * 1024, sha256: "a".repeat(64), downloadUrl: "/api/v1/android-otp/releases/latest/apk" } }
        : { version: "0.1.3", packages: {
            nsis: { fileName: "RPA Agent.exe", sizeBytes: 1200, sha256: "b".repeat(64), downloadUrl: "/api/v1/desktop-agent/releases/latest/nsis" },
            msi: { fileName: "RPA Agent.msi", sizeBytes: 1400, sha256: "c".repeat(64), downloadUrl: "/api/v1/desktop-agent/releases/latest/msi" },
          } };
      return Promise.resolve(new Response(JSON.stringify(payload), { status: 200, headers: { "Content-Type": "application/json" } }));
    }));
    render(<ClientDownloadsPage />);
    await waitFor(() => expect(screen.getByRole("link", { name: "下载 APK" })).toHaveAttribute("href", "/api/v1/android-otp/releases/latest/apk"));
    expect(screen.getByText(/健客短信接收器 · Android OTP v0.3.1/)).toBeInTheDocument();
    expect(screen.getByText(/桌面机器人 v0.1.3/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "下载 EXE" })).toHaveAttribute("href", "/api/v1/desktop-agent/releases/latest/nsis");
    expect(screen.getByRole("link", { name: "下载 MSI" })).toHaveAttribute("href", "/api/v1/desktop-agent/releases/latest/msi");
    for (const label of ["下载 APK", "下载 EXE"]) {
      const link = screen.getByRole("link", { name: label });
      expect(link.closest(".ant-card-extra")).toBeInTheDocument();
      expect(link).toHaveAttribute("download");
      expect(screen.getAllByRole("link", { name: label })).toHaveLength(1);
    }
  });

  it("keeps available installers visible when the other release has not been published", async () => {
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
      const path = new URL(String(input), "http://localhost").pathname;
      if (path.includes("android-otp")) return Promise.resolve(new Response(JSON.stringify({ code: "ANDROID_OTP_RELEASE_NOT_FOUND" }), { status: 404 }));
      return Promise.resolve(new Response(JSON.stringify({ version: "0.1.3", packages: { nsis: { fileName: "RPA Agent.exe", sizeBytes: 1200, sha256: "b".repeat(64), downloadUrl: "/desktop.exe" } } }), { status: 200 }));
    }));
    render(<ClientDownloadsPage />);
    await waitFor(() => expect(screen.getByRole("link", { name: "下载 EXE" })).toBeInTheDocument());
    expect(screen.queryByRole("link", { name: "下载 APK" })).not.toBeInTheDocument();
  });

  it("keeps MSI downloads available without showing an EXE button when NSIS is missing", async () => {
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
      if (String(input).includes("android-otp")) return Promise.resolve(new Response(null, { status: 404 }));
      return Promise.resolve(new Response(JSON.stringify({ version: "0.1.3", packages: { msi: { fileName: "RPA Agent.msi", sizeBytes: 1400, sha256: "c".repeat(64), downloadUrl: "/desktop.msi" } } }), { status: 200 }));
    }));
    render(<ClientDownloadsPage />);
    expect(await screen.findByRole("link", { name: "下载 MSI" })).toHaveAttribute("href", "/desktop.msi");
    expect(screen.queryByRole("link", { name: "下载 EXE" })).not.toBeInTheDocument();
  });
});
