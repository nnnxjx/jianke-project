import os
import sys
from urllib.parse import parse_qs, urlparse
import re
from pathlib import Path
import socket
import tempfile
import uuid
import pandas as pd
import requests
import json
from functools import reduce
from bs4 import BeautifulSoup
import time
import random
import unicodedata


WRITE_LOCK_TIMEOUT_SECONDS = 10
WRITE_LOCK_RETRY_INTERVAL_SECONDS = 0.5
WRITE_RETRY_ATTEMPTS = 3
WRITE_RETRY_INTERVAL_SECONDS = 0.5

# def downloadImgByUrl(url):
#   dir_name = './images'
#   if not os.path.exists(dir_name):
#     os.makedirs(dir_name)
#   smallUrl = url.split('?')[0]
#   imageName = re.findall(r'[^/]+(?!.*\/)', smallUrl)[0]
#   if('.jpg' not in imageName):
#     imageName = imageName.split('.')[0]+ '.jpg'
#   if os.path.exists(dir_name + '/'+imageName):
#     file_path = os.path.join(os.getcwd(),dir_name, imageName)
#     return os.path.normpath(file_path)
#   r = requests.get(url)
#   with open(dir_name + '/'+imageName, 'wb') as f:
#     f.write(r.content)
#   file_path = os.path.join(os.getcwd(),dir_name, imageName)
#   return os.path.normpath(file_path)


def downloadImgByUrl(url, imageName=None):
    dir_name = "./images"
    if not os.path.exists(dir_name):
        os.makedirs(dir_name)
    smallUrl = url.split("?")[0]
    imageName = (
        re.findall(r"[^/]+(?!.*\/)", smallUrl)[0] if imageName is None else imageName
    )
    if ".jpg" not in imageName:
        imageName = imageName.split(".")[0] + ".jpg"
    if os.path.exists(dir_name + "/" + imageName):
        file_path = os.path.join(os.getcwd(), dir_name, imageName)
        return os.path.normpath(file_path)
    r = requests.get(url)
    with open(dir_name + "/" + imageName, "wb") as f:
        f.write(r.content)
    file_path = os.path.join(os.getcwd(), dir_name, imageName)
    return os.path.normpath(file_path)


def readJson(file):
    result = {}
    with open(file, "r") as f:
        result = json.load(f)
    return result


def writeJson(file, content):
    with open(file, "w") as f:
        json.dump(content, f)


def readFiles(excel):
    dfs = pd.read_excel(excel, dtype=str, header=0)
    return dfs


def _get_lock_path(excel):
    excel_path = Path(excel)
    return excel_path.with_suffix(excel_path.suffix + ".lock")


def _build_lock_metadata(token):
    return {
        "token": token,
        "pid": os.getpid(),
        "hostname": socket.gethostname(),
        "created_at": time.time(),
    }


def _read_lock_metadata(lock_path: Path):
    try:
        return json.loads(lock_path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _is_retryable_write_error(error):
    if isinstance(error, FileNotFoundError):
        return False
    if isinstance(error, PermissionError):
        winerror = getattr(error, "winerror", None)
        if winerror in (32, 33):
            return True
        message = str(error).lower()
        retryable_markers = [
            "used by another process",
            "being used by another process",
            "sharing violation",
            "process cannot access the file",
            "busy",
        ]
        return any(marker in message for marker in retryable_markers)
    return False


def _sleep_before_retry(interval_seconds):
    time.sleep(interval_seconds)


def _create_temp_excel_path(excel_path: Path, token, attempt):
    suffix = excel_path.suffix or ".xlsx"
    temp_name = f".{excel_path.stem}.{token}.{attempt}.{uuid.uuid4().hex}{suffix}"
    return excel_path.parent / temp_name


def _cleanup_temp_file(temp_path: Path):
    last_error = None
    for _ in range(WRITE_RETRY_ATTEMPTS):
        if not temp_path.exists():
            return
        try:
            temp_path.unlink()
            return
        except Exception as error:
            last_error = error
            if not _is_retryable_write_error(error):
                return
            _sleep_before_retry(WRITE_RETRY_INTERVAL_SECONDS)
    if last_error and temp_path.exists():
        return


def _release_write_lock(lock_path: Path, token):
    if not lock_path.exists():
        return
    metadata = _read_lock_metadata(lock_path)
    if not metadata or metadata.get("token") != token:
        return
    try:
        lock_path.unlink()
    except FileNotFoundError:
        return


def _acquire_write_lock(lock_path: Path):
    token = uuid.uuid4().hex
    deadline = time.time() + WRITE_LOCK_TIMEOUT_SECONDS
    unreadable_lock_seen = False
    while True:
        try:
            with open(lock_path, "x", encoding="utf-8") as lock_file:
                json.dump(_build_lock_metadata(token), lock_file)
                lock_file.flush()
            return token
        except FileExistsError:
            if _read_lock_metadata(lock_path) is None:
                unreadable_lock_seen = True
            if time.time() >= deadline:
                message = f"Timed out waiting for Excel lock: {lock_path}"
                if unreadable_lock_seen:
                    message = f"{message}; lock metadata is unreadable and may require manual cleanup"
                raise TimeoutError(message)
            _sleep_before_retry(WRITE_LOCK_RETRY_INTERVAL_SECONDS)


def _write_dataframe_to_temp_file(temp_path: Path, dfs: pd.DataFrame):
    writer = None
    try:
        writer = pd.ExcelWriter(temp_path)
        dfs.to_excel(writer, index=False, header=True)
        writer.close()
        writer = None
    finally:
        if writer is not None:
            try:
                writer.close()
            except Exception:
                pass


def writeFiles(excel, dfs: pd.DataFrame):
    excel_path = Path(excel)
    if not excel_path.parent.exists():
        raise FileNotFoundError(
            f"Cannot save file into a non-existent directory: '{excel_path.parent}'"
        )

    lock_path = _get_lock_path(excel_path)
    token = _acquire_write_lock(lock_path)

    try:
        for attempt in range(1, WRITE_RETRY_ATTEMPTS + 1):
            temp_path = _create_temp_excel_path(excel_path, token, attempt)
            try:
                _write_dataframe_to_temp_file(temp_path, dfs)

                for replace_attempt in range(1, WRITE_RETRY_ATTEMPTS + 1):
                    try:
                        os.replace(temp_path, excel_path)
                        return
                    except Exception as error:
                        if (
                            replace_attempt >= WRITE_RETRY_ATTEMPTS
                            or not _is_retryable_write_error(error)
                        ):
                            raise
                        _sleep_before_retry(WRITE_RETRY_INTERVAL_SECONDS)
            except BaseException as error:
                _cleanup_temp_file(temp_path)
                if not isinstance(error, Exception):
                    raise
                if attempt >= WRITE_RETRY_ATTEMPTS or not _is_retryable_write_error(
                    error
                ):
                    raise
                _sleep_before_retry(WRITE_RETRY_INTERVAL_SECONDS)
        raise RuntimeError("Excel write retries exhausted")
    finally:
        _release_write_lock(lock_path, token)


def getItemImages(images, is_rx=False):
    useimages = list(
        filter(
            lambda image: ("isAppDisplay" not in image or image["isAppDisplay"] != 1)
            and (
                "imageUsage" not in image
                or image["imageUsage"] != 3
                and image["imageUsage"] != 4
                and image["imageUsage"] != 5
            ),
            images,
        )
    )
    # 处方药有多张可用图片时，主图只用于展示，不作为详情图返回。
    # 单张图片即使是主图也必须保留，避免调用方拿不到图片。
    if is_rx and len(useimages) > 1:
        useimages = [image for image in useimages if not image.get("isMain", False)]
    return list(
        map(
            lambda image: image["imageUrl"]
            if "http" in image["imageUrl"]
            else "https://img.tianditao.com"
            + image["imageUrl"]
            + "?x-oss-process=style/img800",
            useimages,
        )
    )


def _display_width(text):
    """计算显示宽度：CJK/全角字符计 2，其余计 1。"""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


_PUNCT_RE = re.compile(r'^[^\w\u4e00-\u9fff]+|[^\w\u4e00-\u9fff]+$')


def _strip_punct(token):
    """去掉单个关键词首尾的标点/括号，避免浪费字宽。"""
    return _PUNCT_RE.sub("", token)


def truncate_to_width(text, max_width=24):
    """按显示宽度截断，用于按字宽计数的输入框（如抖音「导购短标题」：24 宽=最多 12 汉字）。

    - CJK/全角字符计 2，ASCII/数字/空格计 1；
    - 以空格分隔的关键词为单位保留，避免把单个词从中间切断；
    - 每个关键词先剔除首尾括号/标点（如 "(同仁堂)"→"同仁堂"）；
    - 若首个关键词即超宽，退化为按字符宽度硬截断。
    """
    if not text:
        return text
    tokens = [_strip_punct(t) for t in re.split(r"\s+", text.strip()) if t]
    width = 0
    kept = []
    for token in tokens:
        sep = 1 if kept else 0
        token_width = _display_width(token)
        if width + sep + token_width > max_width:
            break
        if kept:
            kept.append(" ")
            width += 1
        kept.append(token)
        width += token_width
    result = "".join(kept)
    if result:
        return result
    width = 0
    chars = []
    for ch in text:
        ch_width = 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if width + ch_width > max_width:
            break
        chars.append(ch)
        width += ch_width
    return "".join(chars)


def getwapManual(wapManual):
    imgs = []
    html = BeautifulSoup(wapManual, "html.parser")
    imgTags = html.find_all("img")
    for imgTag in imgTags:
        imgs.append(imgTag.get("src"))
    return imgs


def getParamsToken(url, redirect_param):
    parsed_url = urlparse(url)

    # 从查询字符串中解析参数
    query_params = parse_qs(parsed_url.query)

    # 获取token的值
    # 注意：parse_qs返回的是列表，即使参数只有单个值
    redirect_url = query_params.get(redirect_param, [None])[0]

    parsed_redirect_url = urlparse(redirect_url)

    # 从查询字符串中解析参数
    query_redirect_params = parse_qs(parsed_redirect_url.query)
    token = query_redirect_params.get("token", [None])[0]
    return token


def get_resource_path(relative_path):
    """获取资源文件的绝对路径（优先 PyInstaller → 流程包根 → cwd）。"""
    candidates = []
    try:
        candidates.append(Path(sys._MEIPASS))
    except Exception:
        pass
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "resources").is_dir():
            candidates.append(parent)
            break
    candidates.append(Path.cwd())
    for base in candidates:
        full_path = base / Path(*relative_path.split("/"))
        if full_path.exists():
            return str(full_path)
    raise FileNotFoundError(
        f"Resource not found: {relative_path} (searched: {[str(c) for c in candidates]})"
    )


def wait_random_time(min_seconds=1, max_seconds=3):
    time.sleep(random.uniform(min_seconds, max_seconds))


def getFloatFromStr(text):
    try:
        pattern = r"\d+\.?\d?"
        evaluateMatch = re.search(pattern, text)
        result = float(evaluateMatch.group())
    except:
        result = 0
    return result


def getSpecTotal(spec):
    if spec is None:
        return 0
    packing_nums = list(map(float, re.findall(r"\d+(?:\.\d+)?", spec)))
    packing_reduce = reduce(lambda x, y: x * y, packing_nums) if packing_nums else 0
    return packing_reduce


def isSpecMatch(spec1, spec2):
    # if spec1 is None or spec2 is None:
    #   return False
    # if spec1 in spec2 or spec2 in spec1:
    #   return True
    return getSpecTotal(spec1) == getSpecTotal(spec2)


# def isSpecMatch(spec1, spec2):
#   """
#   智能规格匹配算法，处理平台间规格写法不一致的问题
#   支持24粒*2盒 vs 12粒*2板*2盒，以及12片 vs 12s等单位差异
#   """
#   if spec1 is None or spec2 is None:
#     return False

#   # 标准化规格字符串
#   def normalize_spec(spec):
#     # 统一单位映射 - 只映射简写，不映射标准单位
#     unit_mapping = {
#       's': '片', 'S': '片', 'p': '片', 'P': '片',
#       'l': '粒', 'L': '粒'
#     }

#     # 提取数字和单位 - 保持原始单位不变
#     parts = re.findall(r'(\d+(?:\.\d+)?)\s*([a-zA-Zg袋盒ml片粒支瓶板]*)', str(spec).lower())
#     normalized = []

#     for num, unit in parts:
#       num = float(num)
#       unit = unit.strip()
#       # 只替换简写单位，保留标准单位
#       for old, new in unit_mapping.items():
#         if unit == old.lower():
#           unit = new
#           break
#       normalized.append((num, unit))

#     return normalized

#   # 计算总数量（乘积）
#   def get_total_quantity(normalized_parts):
#     # 只计算包装数量，不包括重量/容量单位
#     quantities = [num for num, unit in normalized_parts if unit in ['片', '粒', '袋', '支', '瓶', '板', '盒', '丸']]
#     return reduce(lambda x, y: x * y, quantities) if quantities else 0

#   # 标准化两个规格
#   norm1 = normalize_spec(spec1)
#   norm2 = normalize_spec(spec2)

#   # 如果标准化后完全相同，直接匹配
#   if norm1 == norm2:
#     return True

#   # 跳过总数量的检查，直接比较药品单位数量

#   # 检查关键规格信息（避免6g*12袋 vs 12g*6袋的混淆，以及10ml vs 56ml的问题）
#   # 提取重量/容量规格（g、mg、ml等）
#   weight1 = [(num, unit) for num, unit in norm1 if unit in ['g', 'mg', 'ml']]
#   weight2 = [(num, unit) for num, unit in norm2 if unit in ['g', 'mg', 'ml']]

#   # 如果都有重量规格，必须完全匹配
#   if weight1 and weight2:
#     # 按单位分组比较
#     weight1_dict = {}
#     weight2_dict = {}
#     for num, unit in weight1:
#       weight1_dict[unit] = weight1_dict.get(unit, 0) + num
#     for num, unit in weight2:
#       weight2_dict[unit] = weight2_dict.get(unit, 0) + num

#     return weight1_dict == weight2_dict

#   # 如果一个有重量规格，一个没有，直接不匹配
#   if bool(weight1) != bool(weight2):
#     return False

#   # 直接比较药品单位的数量
#   def get_drug_quantity(normalized_parts):
#     # 找到第一个药品单位（片、粒、袋、支、丸）的数值
#     main_units = ['片', '粒', '袋', '支', '丸']
#     for num, unit in normalized_parts:
#       if unit in main_units:
#         return num
#     return 0

#   # 直接比较药品单位的数量
#   drug1 = get_drug_quantity(norm1)
#   drug2 = get_drug_quantity(norm2)

#   # 如果都有药品单位且数值相同，则匹配
#   if drug1 > 0 and drug2 > 0 and abs(drug1 - drug2) < 0.001:
#     return True

#   # 如果没有药品单位，检查包装结构
#   pack1 = [(num, unit) for num, unit in norm1 if unit in ['瓶', '盒', '板']]
#   pack2 = [(num, unit) for num, unit in norm2 if unit in ['瓶', '盒', '板']]

#   # 计算包装总数量
#   pack_total1 = reduce(lambda x, y: x * y, [num for num, unit in pack1]) if pack1 else 0
#   pack_total2 = reduce(lambda x, y: x * y, [num for num, unit in pack2]) if pack2 else 0

#   return abs(pack_total1 - pack_total2) < 0.001
