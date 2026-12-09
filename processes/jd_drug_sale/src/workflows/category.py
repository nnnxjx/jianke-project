"""读取标品库类目并在普通发品页核对完整路径。"""

import json
import re
import time

from DrissionPage.errors import ElementLostError

from modules.catalog import FlowError


CATEGORY_URL = "https://wares-jdm.jd.com/ware/categorySelectNew?source=1"
NORMAL_TAB = 'xpath://*[normalize-space(text())="普通发品"]'
SEARCH = ('xpath://input[contains(@placeholder,"输入类目名称") or '
          'contains(@placeholder,"搜索类目") or contains(@placeholder,"请输入类目")]')
NEXT = ('xpath://button[normalize-space(.)="下一步" or '
        '(contains(concat(" ", normalize-space(@class), " "), " jd-button--primary ") '
        'and normalize-space(.)="下一步，完善其他商品信息")]')
EDIT_FORM = 'xpath://form[@title="健康通用名"]'
MATCH = 'css:[data-rpa-jd-category-match="1"]'

# 按可见的搜索下拉结果行计数，近期使用类目和页面类目树属于其他区域。
# 各级名称逐个比较，保留 Rx 和名称里的标点，只忽略末尾的类目数字 ID。
MATCH_CATEGORY_JS = r"""
const expected = JSON.parse(arguments[0]);
const marker = 'data-rpa-jd-category-match';
document.querySelectorAll(`[${marker}]`).forEach(node => node.removeAttribute(marker));
const resultRows = document.querySelectorAll('.category-select-drop .category-dropdown-menu li.jd-dropdown-menu__item');
const matches = [...resultRows].filter(node => {
    const text = node.textContent.trim();
    if (!text.startsWith(expected[0]) || !/[>＞\[]/.test(text)) return false;
    const visible = node.getClientRects().length > 0 && getComputedStyle(node).visibility === 'visible'
        && !node.closest('[hidden], [inert], [aria-hidden="true"]');
    if (!visible) return false;
    const raw = (node.innerText || text).trim();
    let parts = raw.split(/[>＞]/);
    if (parts.length === 1 && /\[\d+\]$/.test(raw)) {
        // 部分类目行用 CSS 绘制分隔符，文本中仍保留每一级的数字 ID。
        parts = raw.split(/(?<=\[\d+\])/).filter(part => part.trim());
    }
    const path = parts.map(part => part.trim().replace(/\s*\[\d+\]\s*$/, '').trim());
    return path.length === expected.length && path.every((part, index) => part === expected[index]);
});
if (matches.length === 1) matches[0].setAttribute(marker, '1');
return matches.length;
"""


def category_path(value):
    parts = tuple(part.strip() for part in re.split(r"[>＞]", value or ""))
    if len(parts) < 3 or not all(parts):
        raise FlowError("BUILD_CATEGORY_INVALID", "京东建品类目为空或路径不完整")
    return parts


def read_build_category(page, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            field = page.ele("css:input#category", timeout=0)
            if field and (value := field.property("value")):
                return category_path(value)
        except ElementLostError:
            pass
        time.sleep(0.25)
    raise FlowError("BUILD_CATEGORY_MISSING", "建品页未返回「建品类目」")


def visible(page, locator):
    return next((element for element in page.eles(locator, timeout=0) if element.states.is_displayed), None)


def wait_for(page, locator, deadline):
    while time.monotonic() < deadline:
        try:
            if element := visible(page, locator):
                return element
        except ElementLostError:
            pass
        time.sleep(0.25)
    return None


def select_publish_category(page, path, timeout):
    page.get(CATEGORY_URL)
    deadline = time.monotonic() + timeout
    normal_tab = wait_for(page, NORMAL_TAB, min(deadline, time.monotonic() + 5))
    if normal_tab and normal_tab.click(by_js=True) is False:
        raise FlowError("CATEGORY_TAB_FAILED", "无法切换到京东「普通发品」")
    search = wait_for(page, SEARCH, deadline)
    if search is None:
        raise FlowError("CATEGORY_SEARCH_MISSING", "普通发品页未找到类目搜索框")
    search.input(path[-1], clear=True)

    # 搜索异步更新。候选稳定后再点击，防止只渲染了第一条结果时提前选择。
    last_count = None
    stable_since = time.monotonic()
    encoded_path = json.dumps(path, ensure_ascii=False)
    while time.monotonic() < deadline:
        count = page.run_js(MATCH_CATEGORY_JS, encoded_path)
        now = time.monotonic()
        if count != last_count:
            last_count = count
            stable_since = now
        if count and now - stable_since >= 0.8:
            if count != 1:
                raise FlowError("CATEGORY_SEARCH_AMBIGUOUS", f"有多条类目路径完全相同：{' > '.join(path)}")
            option = visible(page, MATCH)
            if option is None or option.click(by_js=True) is False:
                raise FlowError("CATEGORY_SELECT_FAILED", f"类目点击失败：{' > '.join(path)}")
            break
        time.sleep(0.25)
    else:
        if last_count and last_count > 1:
            raise FlowError("CATEGORY_SEARCH_AMBIGUOUS", f"有多条类目路径完全相同：{' > '.join(path)}")
        raise FlowError("CATEGORY_SEARCH_NO_MATCH", f"未找到完整路径一致的类目：{' > '.join(path)}")

    deadline = time.monotonic() + timeout
    # 京东搜索选中后可能已打开编辑页，也可能需要点一次「下一步」。
    while time.monotonic() < deadline:
        if visible(page, EDIT_FORM):
            return
        if (next_button := visible(page, NEXT)) and next_button.states.is_enabled:
            if next_button.click() is False:
                raise FlowError("CATEGORY_SELECT_FAILED", "选中类目后无法点击「下一步」")
            if wait_for(page, EDIT_FORM, deadline):
                return
            break
        time.sleep(0.25)
    raise FlowError("PUBLISH_FORM_MISSING", "选中类目后未进入京东医药发品表单")
