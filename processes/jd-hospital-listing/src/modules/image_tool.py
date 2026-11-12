"""按商品 ID 从接口取图，套「京东主图模板」并生成 JFS 链接。

图片来源**直接调用接口**（不再驱动内网 picCrawler）：
  GET {productApiBase}{商品ID}
  返回 mainData.product.productImageUrl（主图）、productImageList（详情图清单）。

**只用这一个接口取图，不做任何兜底/回退**：接口连接失败、HTTP 4xx/5xx、
返回非 JSON 或未返回商品数据，均直接抛 FlowError，由上层把对应错误写回「结果」列。

流程：
  - Excel 已给 JFS 链接时直接复用；
  - 未配置 jfsToolUrl 时，直接把接口主图 URL 作为主图链接返回（上传用）；
  - 配置了 jfsToolUrl 时，下载接口主图 → 跳转到京东主图模板工具（ling.jd.com 羚珑）
    → 上传商品图、套模板、生成 JFS 链接返回（工具交互步骤标注 TODO(联调)）。

涉及真实模板/JFS 生成的环节标注 TODO(联调)，联调时只替换选择器/方法体，不改变调用结构。
"""
from __future__ import annotations

from pathlib import Path
import time
import json

import requests
from PIL import Image, ImageDraw, ImageFont

from .catalog import FlowError

# 商品详情接口（**唯一**取图来源，不做任何回退/兜底）：
#   GET {base}/{productId} → 取主图 / 详情图。
# 该接口返回 mainData.product.productImageUrl 为绝对 URL，详情图在
# mainData.images[].bigImageUrl；接口任何失败都直接报错写回「结果」列。
DEFAULT_PRODUCT_API_BASE = "https://fe-acgi.jianke.com/v2/products"
# acgi/gateway 等其它 host 返回的 productImageUrl、images[].imageUrl 为相对路径（/mall/...），
# 需拼此 CDN 前缀才成可访问的绝对 URL；fe-acgi 直接返回绝对 URL，_abs 兼容两种。
IMAGE_CDN_BASE = "https://img.tianditao.com"
_DEFAULT_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept": "application/json",
}


class ImageTool:
    def __init__(self, page, runtime, product_api_base=None, jfs_tool_url=None, timeout=20,
                 design_login_timeout=600, design_login_poll=3, design_debug=False,
                 white_bg_border_min=0.75, white_bg_overall_min=0.45):
        self.page = page
        self.runtime = runtime
        self.product_api_base = (product_api_base or DEFAULT_PRODUCT_API_BASE).rstrip("/")
        self.jfs_tool_url = jfs_tool_url
        self.timeout = timeout
        # 设计工具未登录时的等待：最长 design_login_timeout 秒（默认 600），每 design_login_poll 秒轮询一次。
        self.design_login_timeout = design_login_timeout
        self.design_login_poll = design_login_poll
        # 调试模式：打开设计工具页后保持标签打开、导出候选选择器并暂停，便于联调填 self.selectors。
        self.design_debug = design_debug
        # 白底识别阈值：边框近白像素占比 >= border_min 且整图近白占比 >= overall_min 才判为白底。
        self.white_bg_border_min = white_bg_border_min
        self.white_bg_overall_min = white_bg_overall_min
        self.session = requests.Session()
        self.session.headers.update(_DEFAULT_HEADERS)
        # 缓存：product_id -> product 字典；详情图单独缓存（acgi 返回在 images[]）
        self._cache = {}
        self._detail_cache = {}
        # 京东主图模板工具（ling.jd.com 羚珑）的选择器，联调时按真实页面校正。
        # 仍带 TODO 占位说明该步骤尚未联调确认。
        self.selectors = {
            "designEditor": "TODO(联调): 编辑器加载完成的判据元素（如画布容器）",
            "designUpload": "TODO(联调): 上传商品图的 <input type=file>",
            "designGenerateJfs": "TODO(联调): 「生成 JFS 链接」按钮",
            "designJfsLink": "TODO(联调): JFS 链接所在的输入框/文本元素",
            "designLoginIndicator": "TODO(联调): 未登录态判据（登录按钮/二维码等）；留空用 URL 含 login/passport/sso 兜底",
        }

    @staticmethod
    def _abs(url):
        """相对路径（/mall/...）拼 CDN 前缀；已是 http(s) 绝对路径则原样返回。"""
        if not url:
            return ""
        url = str(url).strip()
        if url.startswith("//"):
            return "https:" + url
        if url.startswith("/"):
            return IMAGE_CDN_BASE + url
        return url

    # ------------------------------------------------------------------ #
    # 接口取图（唯一来源：product_api_base，不回退其它 host）
    # ------------------------------------------------------------------ #
    def fetch_product(self, product_id):
        """GET {product_api_base}/{product_id}，返回标准化 product 字典。

        兼容两种返回结构：
          - fe-acgi：payload.mainData.product（productImageUrl 为绝对 URL）
          - 其它兼容返回：payload.product 顶层（productImageUrl 为相对路径）
        详情图优先 productImageList；无则退回顶层 images[].imageUrl。

        **任何失败都直接抛 FlowError，不回退到其它接口**：
          连接/超时、HTTP 4xx/5xx、返回非 JSON、未返回商品数据，
          错误码分别为 IMAGE_API_FAILED / IMAGE_API_INVALID / IMAGE_API_EMPTY，
          由上层写回「结果」列。
        """
        product_id = str(product_id)
        if product_id in self._cache:
            return self._cache[product_id]
        url = f"{self.product_api_base}/{product_id}"
        try:
            resp = self.session.get(url, timeout=self.timeout)
            resp.raise_for_status()
            try:
                payload = resp.json()
            except ValueError as exc:
                raise FlowError("IMAGE_API_INVALID",
                                f"商品图片接口返回非 JSON（{product_id}）") from exc
        except (requests.RequestException,) as exc:
            # 连接/超时/HTTP 4xx/5xx 一律视为接口失败，不回退到其它 host。
            raise FlowError("IMAGE_API_FAILED",
                            f"商品图片接口请求失败（{product_id}）: {exc}") from exc
        product = (payload.get("mainData") or {}).get("product")
        if not product:
            product = payload.get("product") or {}
        if not product:
            raise FlowError("IMAGE_API_EMPTY", f"商品图片接口未返回商品数据（{product_id}）")
        detail = self._extract_detail_images(payload, product)
        self._cache[product_id] = product
        self._detail_cache[product_id] = [str(x) for x in detail if x]
        image_url = self._abs(product.get("productImageUrl") or "")
        self.runtime.log("image.fetched", f"已从接口获取商品图片: {image_url}", "images",
                         productId=product_id, imageUrl=image_url)
        return product


    @staticmethod
    def _extract_detail_images(payload, product):
        """详情图清单，兼容多类返回结构：
          1) product.productImageList
          2) 顶层 images[]（imageUrl 相对路径）
          3) mainData.images[]（bigImageUrl / smaImageUrl 绝对 URL）
        """
        lst = product.get("productImageList") or []
        if lst:
            return lst
        def _pick(it):
            if not isinstance(it, dict):
                return None
            return it.get("imageUrl") or it.get("bigImageUrl") or it.get("smaImageUrl")
        src = payload.get("images")
        if isinstance(src, list) and src:
            return [u for u in (_pick(it) for it in src) if u]
        md = payload.get("mainData") or {}
        src2 = md.get("images")
        if isinstance(src2, list):
            return [u for u in (_pick(it) for it in src2) if u]
        return []

    def main_image_url(self, product_id):
        url = self._abs(self.fetch_product(product_id).get("productImageUrl") or "")
        if not url:
            raise FlowError("IMAGE_API_EMPTY", f"接口未返回主图（{product_id}）")
        return url

    def detail_image_urls(self, product_id):
        self.fetch_product(product_id)  # 确保已缓存
        # 直接读缓存里的主图（缺失当空串），不调用 main_image_url 以免主图缺失时抛错；
        # 白底/详情图识别只从详情图数组取，主图是否存在不应阻断。
        main = self._abs(self._cache.get(product_id, {}).get("productImageUrl") or "")
        return [u for u in (self._abs(x) for x in self._detail_cache.get(product_id, []) if x)
                if u and u != main]

    def download(self, url, path):
        try:
            resp = self.session.get(url, timeout=self.timeout)
            resp.raise_for_status()
        except requests.RequestException as exc:
            raise FlowError("IMAGE_DOWNLOAD_FAILED", f"下载图片失败: {exc}") from exc
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(resp.content)
        return str(path.resolve())

    # ------------------------------------------------------------------ #
    # 白底图识别：主图优先，其次按序详情图，命中即止
    # ------------------------------------------------------------------ #
    def _white_bg_score(self, path, step=2, thr=230):
        """计算图片白底程度，返回 (border_white_ratio, overall_white_ratio)。

        - border：四周边框（取短边 12% 宽）的近白像素占比；白底商品图边框几乎全白；
        - overall：整图近白像素占比，用于排除「边框白但整图非白」的异常。
        近白判据：R/G/B 均 >= thr。纯 PIL 实现，不引入 numpy/cv2。
        """
        try:
            im = Image.open(path).convert("RGB")
        except Exception as exc:
            raise FlowError("IMAGE_INVALID", f"白底检测无法读取图片: {exc}") from exc
        w, h = im.size
        px = im.load()
        bw = max(1, int(min(w, h) * 0.12))
        border_total = border_white = 0
        overall_total = overall_white = 0
        for y in range(0, h, step):
            for x in range(0, w, step):
                r, g, b = px[x, y]
                is_w = r >= thr and g >= thr and b >= thr
                overall_total += 1
                if is_w:
                    overall_white += 1
                if y < bw or y >= h - bw or x < bw or x >= w - bw:
                    border_total += 1
                    if is_w:
                        border_white += 1
        border_ratio = border_white / border_total if border_total else 0.0
        overall_ratio = overall_white / overall_total if overall_total else 0.0
        return border_ratio, overall_ratio

    def select_white_bg(self, product_id, directory):
        """从详情图（images 数组）按序识别白底图，命中第一张即返回本地路径（不使用主图）。

        全部非白底时抛 IMAGE_NO_WHITEBG。每张候选都先下载到 directory 并打日志（含白底占比），
        便于回看最终选用了哪张；非白底候选保留为 _candN.jpg 供排查，不自动清理。
        """
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        self.fetch_product(product_id)  # 直接 GET 接口，缓存商品与 images 数组
        # 直接取接口返回的详情图数组（bigImageUrl），不再依赖主图 productImageUrl 是否存在。
        candidates = [self._abs(x) for x in self._detail_cache.get(product_id, []) if x]
        # 去重并保序
        seen, uniq = set(), []
        for u in candidates:
            if u and u not in seen:
                seen.add(u)
                uniq.append(u)
        if not uniq:
            raise FlowError("IMAGE_NO_WHITEBG",
                            f"商品 {product_id} 详情图数组为空，无法识别白底图")
        for idx, url in enumerate(uniq):
            path = directory / f"{product_id}_cand{idx}.jpg"
            self.download(url, path)
            b, o = self._white_bg_score(path)
            hit = b >= self.white_bg_border_min and o >= self.white_bg_overall_min
            self.runtime.log(
                "image.whitebg",
                f"候选[{idx}] border={b:.2f} overall={o:.2f} -> {'白底✓' if hit else '非白底'}",
                "images", productId=product_id, url=url)
            if hit:
                self.runtime.log("image.whitebg_pick",
                                 f"选用白底图(候选{idx}): {path}", "images",
                                 productId=product_id)
                return str(path.resolve())
        raise FlowError("IMAGE_NO_WHITEBG",
                        f"商品 {product_id} 主图与全部详情图均非白底")

    # ------------------------------------------------------------------ #
    # 公开主入口：返回可用于上传主图的链接
    # ------------------------------------------------------------------ #
    def prepare(self, product, directory):
        """返回主图链接（用于直接填 JFS/图片地址输入框）：
        Excel JFS > Excel imageUrl > 接口主图 URL。
        本地套模板生成 PNG 走 compose_local()（不再经羚珑 ling.jd.com）。"""
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        if product.get("jfs"):
            self.runtime.log("image.jfs_reused", "复用 Excel 提供的 JFS 链接", "images",
                             productId=product["productId"])
            return product["jfs"]
        if product.get("imageUrl"):
            return product["imageUrl"]
        return self.main_image_url(product["productId"])

    def compose_local(self, product, directory):
        """本地套模板生成主图 PNG，保存到 directory/{productId}.png，返回绝对路径。

        文件名以「商品ID」命名，天然唯一且与商品绑定（重跑覆盖同名文件即可）。
        商品图优先级：Excel 白底图 > 接口详情图 images 数组里自动识别出的白底图；
        自动识别：仅按序扫描详情图数组，命中第一张白底即用、不再继续（不取主图）。
        药名=品牌+药品名称+规格（空格分隔，缺省自动省略），与商品标题同口径。
        """
        from . import poster
        product_id = product["productId"]
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        out = directory / f"{product_id}.png"

        white_bg = product.get("whiteBgPath")
        if not (white_bg and Path(white_bg).is_file()):
            white_bg = self.select_white_bg(product_id, directory)
        # 主图文案：品牌 + 药品名称 + 规格（如「美扶 伊曲康唑胶囊 0.1g*14粒」），
        # 品牌后空一格接商品名称；品牌/规格为空时自动省略，避免多余空格。
        parts = (product.get("brand"), product.get("drugName"), product.get("spec"))
        drug = " ".join(str(p).strip() for p in parts if p and str(p).strip())
        poster.compose_poster({"drug_name": drug, "drug_img": white_bg}, out)
        self.runtime.log("image.composed_local", f"本地生成主图: {out}", "images",
                         productId=product_id, path=str(out))
        return str(out.resolve())

    # ------------------------------------------------------------------ #
    # 套「京东主图模板」（Pillow 实现，坐标为占位，待联调模板）
    # ------------------------------------------------------------------ #
    def compose_template(self, white_bg_path, drug_name, spec, directory, product_id=None):
        """套「京东主图模板」：把白底图贴到模板画布并写商品名称与规格。

        TODO(联调): 模板文件、贴图坐标、文字位置按真实「京东主图模板」校正；
        当前用 800x800 白底画布占位，仅保证流程可跑通与单测可验证。
        """
        out = directory / f"{(product_id or 'main')}_composed.png"
        canvas = Image.new("RGB", (800, 800), (255, 255, 255))
        try:
            bg = Image.open(white_bg_path).convert("RGB")
            bg.thumbnail((700, 700))
            offset = ((800 - bg.width) // 2, (800 - bg.height) // 2)
            canvas.paste(bg, offset)
        except Exception as exc:
            raise FlowError("IMAGE_INVALID", f"白底图处理失败: {exc}") from exc
        draw = ImageDraw.Draw(canvas)
        try:
            font = ImageFont.truetype("msyh.ttc", 36)
        except Exception:
            font = ImageFont.load_default()
        label = f"{drug_name} {spec}".strip()
        draw.text((40, 740), label, fill=(0, 0, 0), font=font)
        canvas.save(out)
        self.runtime.log("image.composed", "已套模板生成主图", "images",
                         productId=product_id, path=str(out))
        return str(out.resolve())

    # ------------------------------------------------------------------ #
    # 生成 JFS 链接：跳转到京东主图模板工具（ling.jd.com 羚珑）处理
    # ------------------------------------------------------------------ #
    def generate_jfs(self, image_path, product_id):
        """跳转到京东主图模板工具（ling.jd.com 羚珑），替换商品图并生成 JFS 链接。

        步骤（选择器未配置时用文本兜底，仍尝试完整跑通，失败会给出明确日志）：
          1) 新标签打开 jfs_tool_url（复用同一浏览器会话，Cookies 与 JD 共享，登录互不冲突）；
          2) 等待就绪：若页面未登录，等待用户在浏览器中完成登录（最长 design_login_timeout
             秒），登录后再等编辑器加载；期间不关闭标签、不回跳；
          3) 找到商品图槽位（「双击替换商品」），双击唤起替换弹层，本地上传接口主图；
          4) 确认替换（完成选择/确认）；
          5) 点击「生成 JFS / 导出」并读取链接返回。
        design_debug=true 时处理完不关闭标签（keep_open），方便 DevTools 检查。
        """
        if not self.jfs_tool_url:
            raise FlowError("IMAGE_TOOL_NOT_CONFIGURED",
                            "生成 JFS 链接待联调：请配置 jfsToolUrl（京东主图模板工具地址）")
        self.runtime.log("image.jfs_start", f"打开主图模板工具: {self.jfs_tool_url}", "images",
                         productId=product_id)
        # 新标签打开设计工具：复用同一浏览器会话，Cookies 与 JD 共享，登录互不冲突；
        # 与 JD 上架页各自独立标签，互不影响。
        tab = self.page.new_tab(self.jfs_tool_url)
        keep_open = bool(self.design_debug)
        try:
            slot = self._wait_design_ready(tab, product_id)
            self.runtime.log("image.jfs_editor", "编辑器已就绪，开始替换商品图", "images",
                             productId=product_id)
            self._replace_product_image(tab, slot, image_path, product_id)
            self.runtime.log("image.jfs_replaced", "商品图已替换为接口主图", "images",
                             productId=product_id)
            jfs = self._export_jfs(tab, product_id)
            if not jfs:
                self.runtime.log("image.jfs_warn",
                                 "未取到 JFS 链接，将回退使用接口主图继续（请检查生成/导出按钮）",
                                 "images", productId=product_id, level="WARNING")
                return None
            self.runtime.log("image.jfs_done", f"已生成 JFS 链接: {jfs}", "images", productId=product_id)
            return jfs
        finally:
            if not keep_open:
                try:
                    tab.close()
                except Exception:
                    pass

    def _design_ele(self, tab, key, not_impl_msg):
        """取设计工具元素；选择器仍是 TODO 占位或页面无此元素时抛明确错误。"""
        sel = self.selectors.get(key)
        if not sel or str(sel).startswith("TODO"):
            raise FlowError("IMAGE_TOOL_NOT_IMPLEMENTED", not_impl_msg)
        ele = tab.ele(sel, timeout=self.timeout)
        if ele is None:
            raise FlowError("IMAGE_TOOL_ELEMENT_MISSING",
                            f"设计工具未找到元素 {key}（{sel}）")
        return ele

    def debug_jfs(self, image_path, product_id):
        """调试模式：打开设计工具、等登录（若有）、保持标签打开并导出候选选择器。"""
        if not self.jfs_tool_url:
            raise FlowError("IMAGE_TOOL_NOT_CONFIGURED",
                            "调试模式需配置 jfsToolUrl（京东主图模板工具地址）")
        self.runtime.log("image.jfs_start",
                         f"[调试] 打开主图模板工具: {self.jfs_tool_url}（标签保持打开，供 DevTools 检查）",
                         "images", productId=product_id)
        # 复用同一浏览器会话，Cookies 与 JD 共享，登录互不冲突。
        tab = self.page.new_tab(self.jfs_tool_url)
        # 不关闭标签：等登录后导出编辑器页面的候选选择器，并暂停供检查。
        self._debug_wait_and_dump(tab, product_id)
        return None

    def _debug_wait_and_dump(self, tab, product_id):
        """等登录完成 → 导出编辑器页面候选选择器 → 暂停；不关闭标签。

        登录是页面内弹层（URL 不变），故用 _design_login_required 的文本/元素判据等待。
        导出 design_debug.json 与 design_debug.html，并暂停（按 Enter）以便用 DevTools 检查。
        """
        deadline = time.monotonic() + self.design_login_timeout
        noticed = False
        while time.monotonic() < deadline:
            if not self._design_login_required(tab):
                break
            if not noticed:
                self.runtime.log("image.jfs_login",
                                 "设计工具未登录，请在浏览器完成登录后流程继续（标签保持打开）",
                                 "images", productId=product_id)
                noticed = True
            time.sleep(self.design_login_poll)
        else:
            self.runtime.log("image.jfs_debug", "等待登录超时，仍保持页面打开供检查",
                             "images", productId=product_id)
        # 给前端一点渲染时间，再导出（此时应为登录后的编辑器页面）
        time.sleep(3)
        dump = self._dump_design_elements(tab)
        try:
            out_json = Path("design_debug.json")
            out_json.write_text(json.dumps(dump, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                Path("design_debug.html").write_text(tab.html or "", encoding="utf-8")
            except Exception:
                pass
            self.runtime.log("image.jfs_debug", f"候选选择器已导出: {out_json.resolve()}",
                             "images", productId=product_id)
        except Exception as exc:
            self.runtime.log("image.jfs_debug", f"导出失败: {exc}",
                             "images", productId=product_id)
        self.runtime.log("image.jfs_debug",
                         "设计工具标签保持打开。请据此填好 self.selectors 后重跑",
                         "images", productId=product_id)
        # 暂停保持浏览器打开供检查（stdin 不可用时自动跳过）
        try:
            input("\n[调试] 请在浏览器中登录并检查页面，填好 self.selectors 后按 Enter 结束调试：\n")
        except (EOFError, KeyboardInterrupt, Exception):
            pass

    def _dump_design_elements(self, tab):
        """收集页面可交互元素与候选选择器，供联调填 self.selectors。"""

        def desc(ele):
            try:
                tag = ele.tag
            except Exception:
                tag = "?"
            attrs = {}
            for a in ("id", "name", "type", "placeholder", "value", "class"):
                try:
                    v = ele.attr(a)
                    if v:
                        attrs[a] = v
                except Exception:
                    pass
            try:
                txt = (ele.text or "").strip()[:80]
            except Exception:
                txt = ""
            try:
                css = ele.css_path
            except Exception:
                css = ""
            return {"tag": tag, "attrs": attrs, "text": txt, "css_path": css}

        dump = {"url": "", "file_inputs": [], "inputs": [], "buttons": [], "jfs_like": []}
        try:
            dump["url"] = tab.url
        except Exception:
            pass
        try:
            for e in tab.eles('css:input[type=file]'):
                dump["file_inputs"].append(desc(e))
        except Exception:
            pass
        try:
            for e in tab.eles('tag:input'):
                dump["inputs"].append(desc(e))
        except Exception:
            pass
        try:
            for e in tab.eles('tag:button'):
                d = desc(e)
                if d["text"] or d["attrs"]:
                    dump["buttons"].append(d)
        except Exception:
            pass
        try:
            for kw in ("JFS", "jfs", "生成", "导出", "上传", "保存", "下载"):
                for e in tab.eles(f'text:{kw}'):
                    dump["jfs_like"].append(desc(e))
        except Exception:
            pass
        return dump

    def _wait_design_ready(self, tab, product_id):
        """等待设计工具就绪并返回「商品图槽位」元素。

        未登录则等待用户登录（最长 design_login_timeout 秒，期间不关标签、不回跳）。
        就绪判据：优先用 self.selectors['designEditor']，否则靠文本兜底
        （「双击替换商品」等），这样即使还没填选择器也能先跑通主流程。
        返回可双击的商品图槽位元素；超时按「仍在等登录 / 槽位未出现」给出不同错误。
        """
        # 槽位候选判据：designEditor 优先；否则用文本兜底（按特异性排序）。
        slot_candidates = [s for s in [
            self.selectors.get("designEditor"),
            "text:双击替换商品", "text:双击替换", "text:替换商品图", "text:替换商品",
            "text:商品图", "text:本地上传",
        ] if s and not str(s).startswith("TODO")]
        deadline = time.monotonic() + self.design_login_timeout
        noticed = False
        login_tries = 0
        while time.monotonic() < deadline:
            for c in slot_candidates:
                try:
                    ele = tab.ele(c, timeout=0.4)
                except Exception:
                    ele = None
                if ele is not None:
                    # 文本命中的多为 hover 浮层/标签（如「双击替换商品」），不是常驻 DOM，
                    # 点击引用时会消失导致「没有找到元素」。改为取其稳定父容器作为可点击槽位。
                    if str(c).startswith("text:"):
                        try:
                            return ele.parent()
                        except Exception:
                            return ele
                    return ele
            # 登录卡片：自动勾选协议 + 点「外网京东账号登录」，触发 SSO 跳转
            if self._design_login_required(tab):
                if not noticed:
                    self.runtime.log("image.jfs_login",
                                     "检测到羚珑登录卡片，自动勾选协议并点击「外网京东账号登录」",
                                     "images", productId=product_id)
                    noticed = True
                if login_tries < 3:
                    self._accept_design_login(tab, product_id)
                    login_tries += 1
                time.sleep(max(self.design_login_poll, 2))
                continue
            time.sleep(self.design_login_poll)
        # 超时仍未就绪：区分「仍在等登录」与「槽位未出现」
        if self._design_login_required(tab):
            raise FlowError("IMAGE_TOOL_LOGIN_TIMEOUT",
                            f"设计工具等待登录超时（>{int(self.design_login_timeout)}s），请检查登录状态")
        raise FlowError("IMAGE_TOOL_ELEMENT_MISSING",
                        "设计工具未找到商品图槽位（双击替换商品），"
                        "请在 self.selectors['designEditor'] 填写加载判据")

    def _accept_design_login(self, tab, product_id):
        """羚珑登录卡片：勾选「我已阅读并同意」协议 → 点「外网京东账号登录」触发 SSO。

        登录卡片（ling.jd.com 页内弹层，可能在 iframe 中）上有两个按钮：
        外网京东账号登录 / 内网员工ERP账号登录，下方有「我已阅读并同意（外网服务协议）」勾选框。
        未勾选协议时点登录不会跳转，故先确认勾选协议，再点「外网京东账号登录」。
        """
        def _agree_checked_anywhere():
            def _chk(t):
                try:
                    return bool(t.run_js(
                        "var cbs=document.querySelectorAll('input[type=checkbox]');"
                        "for(var i=0;i<cbs.length;i++){if(cbs[i].checked)return true;}"
                        "return false;"))
                except Exception:
                    return False
            if _chk(tab):
                return True
            for fr in self._iter_frames(tab):
                if _chk(fr):
                    return True
            return False

        # 1) 勾选协议：羚珑的同意框常是隐藏 input + 自定义样式，直接点隐藏 input 可能「点了没勾上」，
        #    故优先点「我已阅读并同意」文本（其 label 会切换 checkbox）；用 _ele_anywhere 兼容 iframe。
        if not _agree_checked_anywhere():
            for sel in ('text:我已阅读并同意', 'css:[class*=checkbox]', 'css:input[type=checkbox]'):
                el = self._ele_anywhere(tab, sel)
                if el is None:
                    continue
                try:
                    el.click()
                except Exception:
                    try:
                        el.run_js("this.click();")
                    except Exception:
                        continue
                if _agree_checked_anywhere():
                    break
            if not _agree_checked_anywhere():
                self.runtime.log("image.jfs_login", "协议勾选未生效，尝试 JS 强制勾选",
                                 "images", productId=product_id, level="WARNING")
                try:
                    js = ("var cbs=document.querySelectorAll('input[type=checkbox]');"
                          "for(var i=0;i<cbs.length;i++){"
                          "  cbs[i].checked=true;"
                          "  cbs[i].dispatchEvent(new Event('click',{bubbles:true}));"
                          "  cbs[i].dispatchEvent(new Event('change',{bubbles:true}));"
                          "}")
                    try:
                        tab.run_js(js)
                    except Exception:
                        pass
                    for fr in self._iter_frames(tab):
                        try:
                            fr.run_js(js)
                        except Exception:
                            pass
                except Exception as exc:
                    self.runtime.log("image.jfs_login", f"强制勾选失败: {exc}",
                                     "images", productId=product_id, level="WARNING")
        self.runtime.log("image.jfs_login", f"协议勾选状态: {_agree_checked_anywhere()}",
                         "images", productId=product_id)

        # 2) 点「外网京东账号登录」，触发 SSO（Cookies 与 JD 共享，通常自动跳回编辑器）
        btn = None
        for sel in ('text:外网京东账号登录', 'text:外网京东账号', 'text:外网京东'):
            btn = self._ele_anywhere(tab, sel)
            if btn is not None:
                break
        if btn is not None:
            try:
                btn.click()
                self.runtime.log("image.jfs_login", "已点击「外网京东账号登录」，等待跳转",
                                 "images", productId=product_id)
            except Exception as exc:
                self.runtime.log("image.jfs_login", f"点击「外网京东账号登录」失败: {exc}",
                                 "images", productId=product_id, level="WARNING")
        else:
            self.runtime.log("image.jfs_login",
                             "未找到「外网京东账号登录」按钮（可能已跳转或需手动登录）",
                             "images", productId=product_id, level="WARNING")

    def _design_login_required(self, tab):
        """判断设计工具是否处于未登录态。

        优先用 self.selectors['designLoginIndicator']；未配置时用羚珑登录卡片的默认文本
        （外网京东账号登录 / 内网员工ERP账号登录）兜底；再兜底 URL 含 login/passport/sso。
        注意：羚珑登录是页面内弹层，URL 不变，故必须靠文本/元素判据。
        """
        sel = self.selectors.get("designLoginIndicator")
        if sel and not str(sel).startswith("TODO"):
            try:
                if tab.ele(sel, timeout=0.5) is not None:
                    return True
            except Exception:
                pass
        else:
            # 登录卡片的文本判据（兼容 iframe：用 _ele_anywhere 兜底）
            for txt in ("外网京东账号登录", "内网员工ERP账号登录", "外网服务协议", "我已阅读并同意"):
                if self._ele_anywhere(tab, f'text:{txt}') is not None:
                    return True
        try:
            url = (tab.url or "").lower()
        except Exception:
            url = ""
        return any(k in url for k in ("login", "passport", "sso"))

    # ------------------------------------------------------------------ #
    # 替换商品图：双击槽位 → 本地上传接口主图 → 确认
    # ------------------------------------------------------------------ #
    def _locate_slot_center(self, tab):
        """在画布上扫描鼠标位置，定位商品图槽位中心。

        羚珑编辑器把商品图画在 <canvas> 上，槽位不是独立 DOM 元素，hover 时才浮出
        「双击替换商品」提示。故：把鼠标在画布上由中心向外扫描，找到该浮层可见的位置，
        返回其中心坐标（视口坐标），供按坐标双击。
        返回 None 表示没找到。
        """
        try:
            canvas = tab.ele('#canvas-container', timeout=2)
        except Exception:
            canvas = None
        if canvas is None:
            try:
                canvas = tab.ele('css:canvas', timeout=2)
            except Exception:
                canvas = None
        if canvas is None:
            return None
        try:
            r = canvas.rect
            x0, y0, w, h = r.x, r.y, r.width, r.height
        except Exception:
            return None
        if w <= 0 or h <= 0:
            return None

        # 先快速判断：当前是否已有可见的「双击替换商品」浮层（如加载即显示）
        def _visible_tip_center():
            try:
                tips = tab.eles('text:双击替换商品', timeout=0.1)
            except Exception:
                tips = []
            for tip in (tips or []):
                try:
                    if tip.states.is_displayed:
                        tr = tip.rect
                        return tr.x + tr.width / 2, tr.y + tr.height / 2
                except Exception:
                    try:
                        tr = tip.rect
                        if tr.width > 0 and tr.height > 0:
                            return tr.x + tr.width / 2, tr.y + tr.height / 2
                    except Exception:
                        pass
            return None

        c = _visible_tip_center()
        if c:
            return c

        step = max(20, int(min(w, h) / 8))
        cx, cy = x0 + w / 2, y0 + h / 2
        points = [(cx, cy)]
        rad = step
        max_rad = int(max(w, h))
        while rad <= max_rad:
            for dx in (-rad, 0, rad):
                for dy in (-rad, 0, rad):
                    if dx == 0 and dy == 0:
                        continue
                    px, py = cx + dx, cy + dy
                    if x0 <= px <= x0 + w and y0 <= py <= y0 + h:
                        points.append((px, py))
            rad += step

        from DrissionPage import Actions
        ax = Actions(tab)
        for (px, py) in points:
            try:
                ax.move_to((px, py))
            except Exception:
                pass
            c = _visible_tip_center()
            if c:
                return c
        return None

    def _click_slot_element(self, slot, product_id):
        """兜底：直接对槽位元素做双击（CDP 真实双击 → JS dblclick）。"""
        try:
            slot.click.multi(2)  # DrissionPage: CDP clickCount=2，真实双击
        except Exception as exc:
            self.runtime.log("image.jfs_replace", f"CDP 双击失败，改 JS 触发 dblclick: {exc}",
                             "images", productId=product_id)
            try:
                slot.run_js("this.dispatchEvent(new MouseEvent('dblclick', "
                            "{bubbles:true, view:window}));")
            except Exception as exc2:
                raise FlowError("IMAGE_TOOL_ELEMENT_MISSING",
                                f"无法点击商品图槽位: {exc2}") from exc2

    def _replace_product_image(self, tab, slot, image_path, product_id):
        """在羚珑编辑器里把商品图槽位替换为接口主图。

        真实交互：双击槽位 → 弹出「素材中心」→ 左侧切「我的」→「文件上传」→
        「电脑本地上传」（点击前预置本地文件，DrissionPage 自动填系统文件框）→
        等待上传完成 → 确认（确定/完成/使用）。
        """
        image_path = str(image_path)
        # 1) 在画布上定位商品图槽位（羚珑把图绘在 <canvas> 上，槽位不是独立 DOM），
        #    找到显示「双击替换商品」浮层的位置后，按坐标真实双击，唤起「素材中心」。
        center = self._locate_slot_center(tab)
        if center is not None:
            try:
                from DrissionPage import Actions
                Actions(tab).click(center[0], center[1], times=2)
            except Exception as exc:
                self.runtime.log("image.jfs_replace",
                                 f"坐标双击失败，回退元素点击: {exc}",
                                 "images", productId=product_id)
                self._click_slot_element(slot, product_id)
        else:
            self.runtime.log("image.jfs_replace",
                             "未扫描到「双击替换商品」槽位，回退元素点击",
                             "images", productId=product_id, level="WARNING")
            self._click_slot_element(slot, product_id)
        time.sleep(2)
        # 2) 左侧导航切到「我的」（只有「我的」里才有文件上传入口）
        my_nav = self._find_text(tab, ["我的"])
        if my_nav is not None:
            my_nav.click()
            time.sleep(1.5)
        else:
            self.runtime.log("image.jfs_replace", "未找到「我的」导航，尝试直接上传",
                             "images", productId=product_id, level="WARNING")
        # 3) 点「文件上传」展开上传方式
        upload_entry = self._find_text(tab, ["文件上传"])
        if upload_entry is None:
            raise FlowError("IMAGE_TOOL_ELEMENT_MISSING",
                            "素材中心未找到「文件上传」按钮（请确认已切到「我的」）")
        upload_entry.click()
        time.sleep(1)
        # 4) 点「电脑本地上传」，点击前预置本地文件，DrissionPage 自动填系统文件框
        local_upload = self._find_text(tab, ["电脑本地上传"])
        if local_upload is None:
            raise FlowError("IMAGE_TOOL_ELEMENT_MISSING",
                            "未找到「电脑本地上传」菜单项（请检查文件上传下拉是否展开）")
        try:
            local_upload.click.to_upload(image_path)
        except Exception as exc:
            # 兜底：手动预置文件后再点击
            try:
                tab.set.upload_files(image_path)
                local_upload.click()
            except Exception:
                raise FlowError("IMAGE_TOOL_NOT_IMPLEMENTED",
                                f"本地上传失败（无法预置文件）: {exc}") from exc
        # 5) 等待上传完成（文件进入「我的空间」）
        time.sleep(6)
        self.runtime.log("image.jfs_replace", "已提交本地上传，等待素材生效",
                         "images", productId=product_id)
        # 6) 确认使用上传的图片（确定/完成选择/使用/应用）
        confirm = self._find_text(tab, ["确定", "完成选择", "完成", "应用", "使用"])
        if confirm is not None:
            confirm.click()
            time.sleep(2)
        else:
            self.runtime.log("image.jfs_replace",
                             "未找到确认按钮（确定/完成），上传后可能已自动应用",
                             "images", productId=product_id, level="WARNING")

    def _export_jfs(self, tab, product_id):
        """点击「生成 JFS / 导出」并读取链接；读不到返回 None（调用方回退接口主图）。"""
        gen = self._find_text(tab, ["生成JFS", "生成 JFS", "生成JFS链接", "导出", "复制链接", "保存"])
        if gen is None:
            self.runtime.log("image.jfs_warn", "未找到「生成JFS/导出」按钮",
                             "images", productId=product_id, level="WARNING")
            return None
        gen.click()
        time.sleep(2)
        link = self._find_link_input(tab)
        if link is not None:
            val = (getattr(link, "value", "") or getattr(link, "text", "") or "").strip()
            if val:
                return val
        # 兜底：尝试从系统剪贴板读取（生成 JFS 常自动复制链接）
        try:
            import pyperclip
            clip = pyperclip.paste()
            if isinstance(clip, str) and clip.strip().startswith("http"):
                return clip.strip()
        except Exception:
            pass
        return None

    # ----- 通用的文本/上传控件定位（含 iframe 兜底） ----- #
    def _find_text(self, tab, keywords):
        for kw in keywords:
            for loc in (f"text:{kw}", f"text:{kw}@button", f"text:{kw}@a", f"text:{kw}@div"):
                e = self._ele_anywhere(tab, loc)
                if e is not None:
                    return e
        return None

    def _find_file_input(self, tab):
        return self._ele_anywhere(tab, "css:input[type=file]")

    def _find_link_input(self, tab):
        for sel in ("css:input[placeholder*=链接]", "css:input[placeholder*=JFS]",
                    "css:textarea", "css:input[type=text]", "css:input:not([type])"):
            e = self._ele_anywhere(tab, sel)
            if e is not None:
                v = (getattr(e, "value", "") or "").strip()
                if v and v.startswith("http"):
                    return e
        return None

    def _ele_anywhere(self, tab, locator):
        """在主页面与所有 iframe 中查找元素，命中即返回；找不到返回 None。"""
        for container in (tab, *self._iter_frames(tab)):
            try:
                e = container.ele(locator, timeout=0.4)
            except Exception:
                e = None
            if e is not None:
                return e
        return None

    def _iter_frames(self, tab):
        try:
            frames = tab.get_frames()
        except Exception:
            return []
        if not frames:
            return []
        return list(frames)
