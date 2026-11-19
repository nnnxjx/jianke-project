import argparse
import json
import os
import sys
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE_ROOT / "src"))

from jd_prescription.main import JdPrescription, service


def load_input(path):
    with open(path, encoding="utf-8") as input_file:
        config = json.load(input_file)
    for folder_key in ("download_folder", "csv_folder"):
        folder = config.get(folder_key)
        if folder:
            config[folder_key] = os.path.expandvars(folder)
    env_password = os.getenv("JD_PRESCRIPTION_PASSWORD", "").strip()
    accounts = config.get("accounts")
    if not isinstance(accounts, list) or not accounts:
        raise ValueError("accounts 必须是至少包含一个店铺的数组")
    for index, account in enumerate(accounts):
        if not isinstance(account, dict):
            raise ValueError(f"accounts[{index}] 必须是对象")
        if not account.get("username"):
            raise ValueError(f"accounts[{index}].username 为必填项")
        # 各账号的 JSON 密码优先，环境变量作为兜底。
        account_password = str(account.get("password") or "").strip() or env_password
        if not account_password:
            raise ValueError(
                f"accounts[{index}] 缺少密码：请在 JSON 填写 password "
                f"或设置环境变量 JD_PRESCRIPTION_PASSWORD"
            )
        account["password"] = account_password
    return config


def resolve_platform_input():
    """平台通过 RPA_INPUT_FILE 传参（内容形如 {"input": "<配置路径>"}）；
    解包出真正的配置文件路径，写入 JD_PRESCRIPTION_CONFIG。
    本地直跑无该环境变量时不做任何事。
    """
    input_file = os.environ.get("RPA_INPUT_FILE")
    if not input_file or not Path(input_file).is_file():
        return
    try:
        with Path(input_file).open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, ValueError):
        return
    if isinstance(payload, dict) and isinstance(payload.get("input"), str) and payload["input"].strip():
        config_path = Path(os.path.expandvars(payload["input"].strip()))
        if config_path.is_file():
            os.environ["JD_PRESCRIPTION_CONFIG"] = str(config_path.resolve())


def default_input_path():
    return Path(
        os.getenv("JD_PRESCRIPTION_CONFIG")
        or os.getenv("RPA_INPUT_FILE")
        or PACKAGE_ROOT / "input.local.json"
    ).resolve()


def load_local_env():
    env_file = PACKAGE_ROOT / ".env.local"
    if not env_file.is_file():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key and key not in os.environ:
            os.environ[key] = value.strip().strip("\\\"'")


def main():
    load_local_env()
    resolve_platform_input()
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default=str(default_input_path()))
    args = parser.parse_args()
    if not Path(args.input).is_file():
        parser.error(
            f"输入 JSON 不存在：{args.input}。请将 input.example.json 复制为 input.local.json，"
            "或通过 --input / RPA_INPUT_FILE 指定路径"
        )

    try:
        config = load_input(args.input)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    download_folder = config.get("download_folder")
    csv_folder = config.get("csv_folder")
    failed_accounts = 0
    for account in config["accounts"]:
        jd = None
        try:
            jd = JdPrescription(account, download_folder, csv_folder)
            jd.start()
        except Exception as exc:
            failed_accounts += 1
            print(f"店铺 {account.get('shopName')} 处理失败: {exc}")
            try:
                service.rpawxwebhook("京东", account.get("shopName"))
            except Exception as webhook_exc:
                print(f"发送异常告警失败: {webhook_exc}")
        finally:
            if jd is not None:
                try:
                    jd.stop()
                except Exception as stop_exc:
                    failed_accounts += 1
                    print(f"店铺 {account.get('shopName')} 关闭浏览器失败: {stop_exc}")
    return 1 if failed_accounts else 0


if __name__ == "__main__":
    raise SystemExit(main())
