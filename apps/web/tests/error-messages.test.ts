import { describe, expect, it } from "vitest";
import { mapOtpError, readApiError } from "../src/errorMessages";

describe("OTP 错误码中文映射", () => {
  it("maps phone and channel contention codes to Chinese", () => {
    expect(mapOtpError("PHONE_BUSY")).toContain("手机号");
    expect(mapOtpError("CHANNEL_BUSY")).toContain("通道");
    expect(mapOtpError("DEVICE_CHANNEL_FORBIDDEN")).toContain("设备");
    expect(mapOtpError("CHANNEL_RETIRED")).toContain("退役");
    expect(mapOtpError("OTP_SESSION_EXPIRED")).toContain("超时");
  });

  it("keeps generic fallback for unknown or missing codes", () => {
    expect(mapOtpError(undefined, "默认")).toBe("默认");
    expect(mapOtpError("SOME_NEW_CODE", "默认")).toBe("默认");
    expect(mapOtpError(null)).toBe("操作失败，请稍后重试");
  });

  it("reads a stable code from a non-ok JSON response", async () => {
    const response = { json: async () => ({ code: "PHONE_BUSY" }) } as Response;
    expect(await readApiError(response)).toContain("手机号");
  });

  it("falls back when the error body is not JSON", async () => {
    const response = { json: async () => { throw new Error("bad json"); } } as Response;
    expect(await readApiError(response, "删除失败")).toBe("删除失败");
  });
});
