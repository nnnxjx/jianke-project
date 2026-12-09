const OTP_ERROR_MESSAGES: Record<string, string> = {
  SHOP_DIRECTORY_NOT_CONFIGURED: "店铺目录尚未配置，请联系管理员补齐 Nacos shop_directory",
  SHOP_DIRECTORY_UNAVAILABLE: "店铺目录暂时不可用，请稍后重试",
  PHONE_BUSY: "该手机号已有进行中的验证码流程，请稍后重试",
  CHANNEL_BUSY: "该通道正在处理上一次验证码，请稍后重试",
  DEVICE_CHANNEL_FORBIDDEN: "该通道不属于当前设备，请重新绑定或注册通道",
  CHANNEL_RETIRED: "通道已退役，请新建规则",
  CHANNEL_NOT_FOUND: "通道不存在，请刷新后重试",
  OTP_SESSION_EXPIRED: "本次验证码已超时，请重新发起",
  OTP_EXPIRED: "验证码已过期，请重新获取",
  OTP_ALREADY_CONSUMED: "验证码已被使用，请重新获取",
  OTP_TIMEOUT: "等待验证码超时，请重新发起",
  OTP_CODE_NOT_FOUND: "未能从短信中识别验证码",
  DEVICE_TOKEN_INVALID: "设备凭证无效，请重新绑定设备",
  ACCESS_KEY_INVALID: "AK/SK 无效或已停用，请检查凭证",
  QUEUE_NAME_EXISTS: "队列名称已存在",
  QUEUE_NOT_FOUND: "队列不存在，请刷新后重试",
  QUEUE_IN_USE: "队列仍被通道引用，无法删除",
  IDEMPOTENCY_CONFLICT: "请求重复但内容不一致，请核对后重试",
  TOKEN_EXPIRED: "登录已过期，请重新登录",
  FORBIDDEN: "没有操作权限",
  VALIDATION_ERROR: "填写内容不合法，请检查后重试",
  RESOURCE_NOT_FOUND: "资源不存在，请刷新后重试",
  USERNAME_REQUIRED: "缺少操作人用户名",
  USERNAME_ENCODING_INVALID: "用户名编码无效",
};

/** Map a stable API error code to a Chinese message, with a safe fallback. */
export function mapOtpError(code: string | undefined | null, fallback = "操作失败，请稍后重试"): string {
  if (!code) return fallback;
  return OTP_ERROR_MESSAGES[code] ?? fallback;
}

/** Extract a stable error code from an unknown HTTP/fetch failure. */
export async function readApiError(response: Response, fallback = "操作失败，请稍后重试"): Promise<string> {
  let code: string | undefined;
  try {
    const payload = await response.json();
    if (payload && typeof payload.code === "string") code = payload.code;
  } catch {
    // Non-JSON error body: fall back to the generic message.
  }
  return mapOtpError(code, fallback);
}
