from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZipFile
import requests
import yaml

from .packaging import MAX_PACKAGE_BYTES, MAX_PACKAGE_FILES, prepared_package
from .parameter_schema import validate_parameter_schema


def read_package(path: Path) -> tuple[dict, str, int]:
    with prepared_package(path) as package:
        return _read_zip_package(package)


def _read_zip_package(path: Path) -> tuple[dict, str, int]:
    if path.stat().st_size > MAX_PACKAGE_BYTES:
        raise ValueError('流程 ZIP 超过 200 MiB')
    raw = path.read_bytes()
    if not raw:
        raise ValueError("流程包为空")
    try:
        archive_context = ZipFile(path)
    except (BadZipFile, OSError) as exc:
        raise ValueError("流程包不是有效 ZIP 文件") from exc
    with archive_context as archive:
        infos = archive.infolist()
        if len(infos) > MAX_PACKAGE_FILES:
            raise ValueError(f'流程包文件数超过 {MAX_PACKAGE_FILES}')
        names = set()
        for info in infos:
            normalized = info.filename.replace("\\", "/")
            safe_path = PurePosixPath(normalized)
            if safe_path.is_absolute() or ".." in safe_path.parts:
                raise ValueError("流程包包含不安全路径")
            if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                raise ValueError("流程包不允许包含符号链接")
            if not info.is_dir() and not normalized.endswith('/'):
                names.add(normalized)
        if "rpa.yaml" not in names:
            raise ValueError("流程包缺少 rpa.yaml")
        manifest = yaml.safe_load(archive.read("rpa.yaml"))
        if not isinstance(manifest, dict):
            raise ValueError("rpa.yaml 必须是对象")
        code = str(manifest.get("code", "")).strip()
        version = str(manifest.get("version", "")).strip()
        runtime = manifest.get("runtime") or {}
        entrypoint = str(runtime.get("entrypoint", ""))
        lockfile = str(runtime.get("lockfile", ""))
        outputs = manifest.get('outputs', {})
        if not isinstance(outputs, dict):
            raise ValueError('outputs 必须为对象，outputs.enabled 必须是 true 或 false')
        result_enabled = outputs.get('enabled', False)
        if type(result_enabled) is not bool:
            raise ValueError('outputs.enabled 必须是 YAML true 或 false')
        result_path = str(outputs.get("resultSchema", "schemas/result.json"))
        if not code or not version:
            raise ValueError("rpa.yaml 必须包含 code 和 version")
        required = [('入口', entrypoint), ('lock 文件', lockfile)]
        if result_enabled:
            required.append(('结果 Schema', result_path))
        missing = [f'{role}: {filename or "（rpa.yaml 未配置）"}' for role, filename in required if not filename or filename not in names]
        if missing:
            raise ValueError('流程包缺少必需文件：' + '；'.join(missing))
        result_schema = None
        if result_enabled:
            try:
                result_schema = json.loads(archive.read(result_path).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError(f"{result_path} 必须是有效 JSON") from exc
            if not isinstance(result_schema, dict):
                raise ValueError(f"{result_path} 必须是 JSON 对象")
        validate_parameter_schema(manifest.get('parameters', {'type': 'object'}))
        browser = manifest.get('browser', {})
        if not isinstance(browser, dict):
            raise ValueError('MANAGED_PROFILE_MANIFEST_INVALID')
        if 'managedProfileSupported' in browser:
            enabled = browser['managedProfileSupported']
            kinds = browser.get('supportedTypes')
            context = manifest.get('shopContext')
            if (type(enabled) is not bool or (enabled and (
                    not isinstance(kinds,list) or not kinds or any(k not in ('chrome','sincerely') for k in kinds)
                    or not isinstance(context,dict) or not isinstance(context.get('platformCode'),str)
                    or not context['platformCode'].strip() or len(context['platformCode'])>32))):
                raise ValueError('MANAGED_PROFILE_MANIFEST_INVALID')
    return manifest, hashlib.sha256(raw).hexdigest(), len(raw)


def cmd_validate(args: argparse.Namespace) -> int:
    manifest, digest, size = read_package(Path(args.package))
    outputs = manifest.get('outputs', {})
    enabled = outputs.get('enabled', False)
    print(json.dumps({"code": manifest["code"], "version": manifest["version"], "name": manifest.get("name", manifest["code"]), "resultEnabled": enabled, "resultSchema": (outputs.get("resultSchema", "schemas/result.json") if enabled else None), "sha256": digest, "size": size}, ensure_ascii=False, indent=2))
    return 0


def cmd_create(args: argparse.Namespace) -> int:
    if not args.username or not args.username.strip():
        raise ValueError("用户名不能为空")
    with prepared_package(Path(args.package)) as package:
        return _create_from_zip(args, package)


def _create_from_zip(args: argparse.Namespace, package: Path) -> int:
    manifest, digest, size = _read_zip_package(package)
    # Send manifest values as the only onboarding metadata.  This keeps CLI,
    # Web and API creation deterministic when the same ZIP is used twice.
    data = {
        "code": manifest["code"],
        "version": manifest["version"],
        "name": manifest.get("name", manifest["code"]),
        "description": manifest.get("description", ""),
        "owner": manifest.get("owner", ""),
    }
    with package.open("rb") as stream:
        username = args.username.strip()
        response = requests.post(f"{args.api.rstrip('/')}/api/v1/processes/with-version", params={"username": username}, data=data, files={"package": (package.name, stream, "application/zip")}, timeout=args.timeout)
    if not response.ok:
        try:
            detail = response.json()
        except ValueError:
            detail = response.text
        raise SystemExit(f"流程创建失败（HTTP {response.status_code}）：{detail}")
    result = response.json()
    result["localArtifactSha256"] = digest
    result["localArtifactSize"] = size
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="rpa-process", description="校验并创建 RPA 流程")
    sub = parser.add_subparsers(dest="command", required=True)
    validate = sub.add_parser("validate", help="校验流程目录或 ZIP，并输出元数据及 ZIP 指纹")
    validate.add_argument("package", type=Path, help="包含 rpa.yaml 的目录，或已有 ZIP 文件")
    validate.set_defaults(func=cmd_validate)
    create = sub.add_parser("create", aliases=["publish"], help="使用流程包创建流程并发布首个版本")
    create.add_argument("--api", required=True, help="RPA API 地址")
    create.add_argument("--package", required=True, type=Path, help="流程目录（自动打包），或已有 ZIP 文件")
    create.add_argument("--username", required=True)
    create.add_argument("--timeout", type=float, default=60)
    create.set_defaults(func=cmd_create)
    try:
        return args_func(parser.parse_args())
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


def args_func(args: argparse.Namespace) -> int:
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
