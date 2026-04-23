from enum import Enum
class signEnum (Enum):
  succeed = "已申报"
  success = "申报成功"
  fail = "申报失败"
  neitherbe = "无法申报"

class errorEnum(Enum):
  timeout="超时,网络不佳"
  nomessage = "没有得到短信验证码"
  failchangelian = "联络人修改失败"
  norecord ="企业已注销"
  succeed = "已申报"