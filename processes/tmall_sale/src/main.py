import sys
import os
import time
import traceback
from pathlib import Path
from urllib.parse import urlsplit
from selenium.webdriver.common.keys import Keys
from selenium import webdriver
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
from selenium.webdriver import ActionChains
from selenium.common.exceptions import ElementClickInterceptedException, ElementNotInteractableException, InvalidSessionIdException, NoSuchElementException, NoSuchWindowException, StaleElementReferenceException, TimeoutException, WebDriverException
from common.utils import base
from common.utils.driver import Driver
from common.utils.driver import undriver_detection
from rpa_sdk import profiles
from common.service.service import getProduct
from common.service.banned_channel import BannedChannelPreflight, product_code_from_row, read_shop_name
import pandas as pd
import random
import pyautogui
from common.service.price_precheck import check_one_product, get_shared_client

import normalized_search
import product_identity
from modules.login import LoginError, LoginSettings, ensure_logged_in


CATEGORY_URL = 'https://sell.publish.tmall.com/tmall/ai/category.htm'
SEARCH_INPUT_XPATH = '//span[contains(@class,"header-search")]//input'
SEARCH_ENTRY_XPATH = (
    '//div[contains(concat(" ",normalize-space(@class)," ")," sell-component-ai-category-bootstrap ")]'
    '/div[contains(concat(" ",normalize-space(@class)," ")," sell-component-ai-category-bootstrap-block ")'
    ' and div[contains(concat(" ",normalize-space(@class)," ")," title ") and normalize-space(.)="搜索发品"]]'
    '/button[contains(concat(" ",normalize-space(@class)," ")," model-button ") and normalize-space(.)="开启"]'
)
SEARCH_BUTTON_XPATH = '//span[contains(@class,"next-input-group-addon")]//button'
RESULT_CONTAINER_XPATH = '//div[contains(@class,"sell-component-general-category-search-result")]'
SPU_RESULT_XPATH = RESULT_CONTAINER_XPATH + '//div[contains(@class,"sell-component-general-category-result-spu")]'
NEXT_BUTTON_XPATH = '//div[contains(@class,"sell-component-general-category-footer")]//div[contains(@class,"right-bar")]//button'
PRODUCT_CARD_XPATH = RESULT_CONTAINER_XPATH + '//div[contains(@class,"sell-component-general-category-product-card")]'
EMPTY_VIEW_XPATH = RESULT_CONTAINER_XPATH + '//*[normalize-space(.)="暂无内容"]'
ACTIVE_LOADING_XPATH = RESULT_CONTAINER_XPATH + '//*[@aria-busy="true" or contains(concat(" ",normalize-space(@class)," ")," next-loading-show ")]'
CATEGORY_SEARCH_TIMEOUT = 60
MAIN_IMAGE_UPLOAD_INPUT_XPATH = '//form[@role="grid"]//input[@type="file"]'
MAIN_IMAGE_UPLOAD_DONE_XPATH = '//form[@role="grid"]//button[.="完成"]'
PRESCRIPTION_SALE_PROPERTY_PREFERRED = ("标准装", "1盒装")
# 上架方式开关：True=立刻上架，False=放入仓库（默认）
INSTANT_SHELF = True
MEDIA_COOKIE_SITE_EXCEPTIONS = (
    'https://[*.]taobao.com,https://sell.publish.tmall.com',
)
READ_BOX_COUNT_SCRIPT = r"""
const root = document.getElementById('struct-saleProp');
const state = {values: [], expanded: false};
if (!root) return state;
const visible = element => element.getClientRects().length > 0 &&
  getComputedStyle(element).visibility !== 'hidden';
const boxes = new Set();
const add = element => {
  const select = element.matches('.next-select-single') ? element : element.querySelector('.next-select-single');
  const control = select || element;
  if (visible(control)) boxes.add(control);
};
for (const input of root.querySelectorAll('input[placeholder]')) {
  if (!(input.getAttribute('placeholder') || '').includes('盒数')) continue;
  add(input.closest('.next-select-single') || input.closest('.sell-measurement-sale-props-item') || input);
}
for (const box of root.querySelectorAll('.sell-measurement-sale-props-item')) add(box);
// A selected dropdown may remove its empty-state placeholder after rendering.
for (const row of root.querySelectorAll('li.sell-component-common-sale-props-option-item')) {
  const selects = [...row.querySelectorAll('.next-select-single')].filter(visible);
  if (selects.length === 2 && selects[0].classList.contains('first-item')) add(selects[1]);
}
for (const box of boxes) {
  if (box.matches('.next-select-single')) {
    const selected = box.querySelector('.next-select-values');
    const names = selected ? [...selected.querySelectorAll('em[title]')].map(element =>
      element.getAttribute('title') || element.textContent || '') : [];
    state.values.push(...(names.length ? names : [selected ? (selected.textContent || '').trim() : '']));
    state.expanded ||= box.getAttribute('aria-expanded') === 'true' ||
      !!box.querySelector('input[aria-expanded="true"]');
  } else {
    const inputs = box.matches('input') ? [box] : [...box.querySelectorAll('input[placeholder]')].filter(element =>
      (element.getAttribute('placeholder') || '').includes('盒数') && visible(element));
    state.values.push(...(inputs.length ? inputs.map(element => element.value || '') : ['']));
    state.expanded ||= !!box.querySelector('[aria-haspopup="true"][aria-expanded="true"]');
  }
}
return state;
"""
INSTALL_CATEGORY_SEARCH_OBSERVER_SCRIPT = """
const stateKey = '__tmallCategorySearchState';

const previousState = window[stateKey];
if (previousState && previousState.observer) {
  previousState.observer.disconnect();
}
const result = arguments[0];
const resultSelector = '.sell-component-general-category-search-result';
const categoryRoot = document.querySelector('.sell-component-general-category');
const root = result && result.parentElement ? result.parentElement : categoryRoot;
if (!root) {
  window[stateKey] = {version: -1, observer: null};
  return false;
}
const touchesResult = (mutation) => {
  const target = mutation.target.nodeType === Node.ELEMENT_NODE
    ? mutation.target
    : mutation.target.parentElement;
  if (target && target.closest(resultSelector)) {
    return true;
  }
  return [...mutation.addedNodes, ...mutation.removedNodes].some((node) =>
    node.nodeType === Node.ELEMENT_NODE &&
    (node.matches(resultSelector) || node.querySelector(resultSelector))
  );
};
const state = {version: 0, observer: null};
const observer = new MutationObserver((mutations) => {
  if (mutations.some(touchesResult)) {
    state.version += 1;
  }
});
observer.observe(root, {
  attributes: true,
  characterData: true,
  childList: true,
  subtree: true,
});
state.observer = observer;
window[stateKey] = state;
return true;
"""
CATEGORY_SEARCH_MUTATION_VERSION_SCRIPT = """
return window.__tmallCategorySearchState
  ? window.__tmallCategorySearchState.version
  : -1;
"""


class PrecheckUnavailable(RuntimeError):
  code = 'PRECHECK_UNAVAILABLE'


class TmallShelve():
  def __init__(self, excel_path=None, work_dir=None, login_settings=None):
        self.platform = 1
        self.login_settings = login_settings or LoginSettings()
        self.browser = profiles.start_selenium(lambda path: undriver_detection(
          path,
          allow_third_party_cookies=True, restore_session=True,
          cookie_site_exceptions=MEDIA_COOKIE_SITE_EXCEPTIONS,
        )) if profiles.managed() else undriver_detection(
          self.login_settings.profile_name,
          allow_third_party_cookies=True,
          restore_session=True,
          cookie_site_exceptions=MEDIA_COOKIE_SITE_EXCEPTIONS,
        )
        self.excel = excel_path or os.path.join(os.getcwd(), 'data', 'tmall.xlsx')
        work = Path(work_dir or os.getcwd())
        work.mkdir(parents=True, exist_ok=True)
        self.result_excel = str(work / f"{Path(self.excel).stem}-result.xlsx")
        # 创建一个ChromeOptions对象，用于配置Chrome浏览器的设置
        self.driver = Driver(self.browser)
        self.error_message = ''
        self.identity_result_detail = ''
        self.image_list = []
        self.banned_preflight = None

  def trace(self, message):
    print(f"[tmall_sale {time.strftime('%H:%M:%S')}] {message}")

  def save_results(self, dfs):
    dfs.to_excel(self.result_excel, index=False)
    dfs.to_excel(self.excel, index=False)

  def is_browser_closed_error(self, e):
    if isinstance(e, (InvalidSessionIdException, NoSuchWindowException)):
      return True
    message = str(e).lower()
    return any(keyword in message for keyword in [
      'invalid session id',
      'no such window',
      'target window already closed',
      'web view not found',
      'chrome not reachable',
      'disconnected',
      'failed to check if window was closed',
    ])

  
  def _failure_message(self):
    if self.error_message:
      return self.error_message
    for xpath in (
        '//div[@class="error-content-detail"]',
        '//div[@class="sell-component-info-wrapper-message-wrap"]',
        '//div[@class="error-content-title"]',
    ):
      if self.driver.doesWebElementExist(xpath):
        return self.driver.find_element(xpath).text
    return '未知错误'

  def login(self, *, confirm_shop=False):
    ensure_logged_in(self.browser, self.login_settings, self.trace)
    target = self.login_settings.shop_name
    if not (confirm_shop or target):
        return None
    try:
        shop = read_shop_name(self.browser, 'tmall', timeout=30)
    except Exception as exc:
        self.error_message = f'禁售校验失败，禁止上架：无法读取店铺名称: {exc}'
        self.trace(self.error_message)
        raise PrecheckUnavailable(self.error_message) from exc
    if target and target != shop:
        raise LoginError("SHOP_MISMATCH", f"当前店铺「{shop}」与任务店铺「{target}」不一致")
    self.trace(f"登录店铺已确认: {shop}")
    return shop

  def start(self, runtime):
    items = []
    shop = self.login(confirm_shop=True)
    self.banned_preflight = BannedChannelPreflight('tmall', shop, client=get_shared_client())

    dfs = base.readFiles(self.excel)
    if '结果' not in dfs.columns:
        dfs['结果'] = ''

    for index, df in dfs.iterrows():
        started = time.monotonic()
        item = {
            "productId": str(df.get('商品编码') or ''),
            "row": int(index) + 1,
            "status": "FAILED",
            "errorCode": None,
            "message": None,
            "screenshot": None,
            "url": None,
            "durationMs": 0,
        }
        stopped = False
        try:
            if pd.notna(df['结果']) and str(df['结果']) not in ('', 'nan'):
                item.update(status="SKIPPED", message=str(df['结果']))
                continue

            decision = self.banned_preflight.check(product_code_from_row(df))
            if not decision.allowed:
                dfs.at[index, '结果'] = decision.message
                item.update(status="BLOCKED", errorCode="BANNED_BLOCKED", message=decision.message)
                self.trace(f"商品禁售前置拦截: {decision.message}")
                continue

            passed, msg = check_one_product(
                df, platform="tmall",
                shop_name=self.banned_preflight.shop_name, channel_code=None)
            if not passed:
                dfs.at[index, "结果"] = msg
                item.update(status="BLOCKED", errorCode="PRICE_BLOCKED", message=msg)
                continue

            if self.single_handle(df):
                detail = self.identity_result_detail
                text = '上传成功' + (f'（{detail}）' if detail else '')
                dfs.at[index, '结果'] = text
                item.update(status="SUCCEEDED", message=text)
                print(f"商品 {df['商品名称']} 上传成功")
            else:
                message = self._failure_message()
                dfs.at[index, '结果'] = f'上传失败,{message}'
                item.update(status="FAILED", errorCode="PUBLISH_FAILED", message=message)
                print(f"商品 {df['商品名称']} 上传失败")
        except Exception as e:
            traceback.print_exc()
            self.trace(
                f"行处理异常: productId={df.get('商品编码')} "
                f"url={getattr(self.browser, 'current_url', '')} detail={e}")
            if self.is_browser_closed_error(e):
                print(f"检测到浏览器已关闭，停止任务，不再标记剩余 Excel 数据: {e}")
                item.update(status="FAILED", errorCode="BROWSER_CLOSED", message=str(e))
                stopped = True
            else:
                dfs.at[index, '结果'] = f'上传失败,系统错误: {str(e)}'
                item.update(status="FAILED", errorCode="PROCESS_FAILED", message=str(e))
        finally:
            item["durationMs"] = round((time.monotonic() - started) * 1000)
            items.append(item)
            runtime.complete(items)
            self.save_results(dfs)
        if stopped:
            break
    return items


        


  def single_handle(self, df):
    self.error_message = ''
    self.identity_result_detail = ''
    if not self.search(df):
      return False
    time.sleep(random.randint(1,3))
    WebDriverWait(self.browser, 60).until(
        EC.visibility_of_element_located((By.XPATH, '//div[@id="base-card"]')),
        "点击下一步后 60s 未进入编辑页(base-card)",
    )
    time.sleep(random.randint(1,3))
    self.browser.execute_script('window.onbeforeunload = function() {};')
    id = df['商品编码']
    type = df['类型']
    productData = getProduct(id)
    if not self.verify_product_identity(productData):
      return False
    if not self.basic_info(df, productData):
      return False
    time.sleep(random.randint(1,3))
    if not self.sale_info(df):
      return False
    time.sleep(random.randint(1,3))
    if not self.transfer_info(df):
      return False
    time.sleep(1)
    if not self.image_info(df):
      print("image_info部分失败")
      return False
    if not self.submit():
      return False
    return True

  def verify_product_identity(self, product_data):
    self.identity_result_detail = ''
    product = product_data.get('product') if isinstance(product_data, dict) else None
    if not isinstance(product, dict):
      self.error_message = '商品身份核验失败：健客商品资料不可用'
      self.trace(self.error_message)
      return False
    actual = {}
    def read_identity(_driver):
      nonlocal actual
      fields = self.browser.execute_script(product_identity.READ_IDENTITY_SCRIPT)
      fields = fields if isinstance(fields, dict) else {}
      actual = {key: product_identity.unique_value(fields.get(key)) for key, _label in product_identity.IDENTITY_FIELDS}
      return actual if all(actual.values()) else False
    try:
      # Source omissions fail immediately; page controls may still be loading.
      if all(product_identity.clean(product.get(key)) for key, _label in product_identity.IDENTITY_FIELDS):
        WebDriverWait(self.browser, 10, ignored_exceptions=(StaleElementReferenceException,)).until(read_identity)
    except (TimeoutException, WebDriverException) as exc:
      details = '；'.join(f'{label}={actual.get(key) or "<未读取或存在歧义>"}' for key, label in product_identity.IDENTITY_FIELDS)
      self.error_message = f'商品身份核验失败：页面身份字段读取失败（{type(exc).__name__}）；{details}'
      self.trace(self.error_message)
      return False
    reason = product_identity.compare_identity(product, actual)
    if reason:
      self.error_message = '商品身份核验失败：' + reason
      self.trace(self.error_message)
      return False
    self.identity_result_detail = f'生产企业：预期={product["manufacturer"]}，页面={actual["manufacturer"]}'
    self.trace(f'商品身份核验通过：通用名={actual["commonTitle"]}，生产企业={actual["manufacturer"]}，批准文号={actual["approvalNumber"]}')
    return True

  def close_guide_overlay(self):
    """Close or neutralize page guides that intercept Selenium clicks."""
    for xpath in [
      '//*[@id="driver-popover-item"]//button[contains(@class,"driver-close-btn")]',
      '//button[contains(@class,"driver-close-btn")]',
      '//*[contains(@class,"guideDesc")]//button',
    ]:
      try:
        ele = self.browser.find_element(By.XPATH, xpath)
        self.browser.execute_script("arguments[0].click();", ele)
        time.sleep(random.randint(1,3))
      except Exception:
        pass
    self.browser.execute_script("""
      document.querySelectorAll('#driver-popover-item, [class*="guideDesc"]').forEach(function (ele) {
        var cur = ele;
        while (cur && cur !== document.body) {
          var marker = ((cur.id || '') + ' ' + (cur.className || '')).toString();
          if (marker.indexOf('driver-popover') >= 0 || marker.indexOf('guide') >= 0) {
            cur.style.pointerEvents = 'none';
            cur.style.display = 'none';
          }
          cur = cur.parentElement;
        }
        ele.style.pointerEvents = 'none';
        ele.style.display = 'none';
      });
    """)

  def safe_input(self, xpath, value):
    self.close_guide_overlay()
    ele = WebDriverWait(self.browser, 10).until(EC.presence_of_element_located((By.XPATH, xpath)))
    self.browser.execute_script("arguments[0].scrollIntoView({block: 'center', inline: 'center'});", ele)
    self.browser.execute_script("arguments[0].focus();", ele)
    ele.send_keys(Keys.CONTROL + 'a')
    ele.send_keys(value)
    self.driver.element_blur()
    return True

  def close_native_file_dialog(self):
    self.trace("upload_images: 尝试关闭系统文件选择框")
    try:
      time.sleep(random.randint(1,3))
      pyautogui.press('esc')
      time.sleep(random.randint(1,3))
    except Exception as e:
      self.trace(f"upload_images: 关闭系统文件选择框失败={e}")

  def _wait_for_upload_input(self, timeout=30):
    return WebDriverWait(self.browser, timeout).until(
      EC.presence_of_element_located((By.XPATH, MAIN_IMAGE_UPLOAD_INPUT_XPATH))
    )

  def _wait_for_reusable_upload_input(self, _previous_input, timeout=60):
    def reusable_input(_driver):
      for upload_input in self.browser.find_elements(By.XPATH, MAIN_IMAGE_UPLOAD_INPUT_XPATH):
        try:
          value = (upload_input.get_attribute('value') or '').strip()
          if upload_input.is_enabled() and not value:
            return upload_input
        except StaleElementReferenceException:
          continue
      return False

    return WebDriverWait(self.browser, timeout).until(reusable_input)

  def select_box_count(self, count='1', unit_title='盒'):
    self.close_guide_overlay()
    self.trace(f"sale_info: 准备填写盒数，数量={count}，单位={unit_title}")
    overlay_xpath = '//div[@id="struct-saleProp"]//div[contains(@class,"sell-measurement-sale-props-item")]//div[contains(@class,"overlay")]'
    box_input_xpath = '//div[@id="struct-saleProp"]//input[@placeholder="盒数(必选)"]'
    popup_xpath = '//div[contains(@class,"sell-info") and contains(@class,"overlay-info") and not(contains(@style,"display: none"))]'
    popup_input_xpath = f'{popup_xpath}//input[not(@readonly)]'
    unit_selector_xpath = f'{popup_xpath}//span[contains(@class,"next-select-single")]'
    unit_option_xpath = f'//div[@class="sell-o-select-options"]//div[@class="options-item" and @title="{unit_title}"]'
    combined_value = f'{count}{unit_title}'
    combined_option_xpath = (
      '//div[contains(concat(" ",normalize-space(@class)," ")," sell-o-select-options ")]'
      f'//div[contains(concat(" ",normalize-space(@class)," ")," options-item ") and @title="{combined_value}"]'
    )

    def confirm_box_count():
      last_state = {}
      def selected(_driver):
        nonlocal last_state
        last_state = self.browser.execute_script(READ_BOX_COUNT_SCRIPT)
        if not isinstance(last_state, dict):
          return False
        values = last_state.get('values') or []
        return bool(values) and not last_state.get('expanded', True) and all(
          isinstance(value, str) and ''.join(value.split()) == combined_value for value in values
        )

      try:
        WebDriverWait(self.browser, 10).until(selected)
      except TimeoutException as exc:
        raise RuntimeError(
          f"销售属性盒数未成功保存为{combined_value}，已中止当前商品上架；读取状态={last_state}"
        ) from exc
      # 弹层必须真的消失，否则残留的遮罩会拦截后续导购图/提交按钮的点击
      popup_xpath = (
        '//div[contains(@class,"sell-info") and contains(@class,"overlay-info") '
        'and not(contains(@style,"display: none"))]'
      )
      try:
        WebDriverWait(self.browser, 5).until(
          EC.invisibility_of_element_located((By.XPATH, popup_xpath))
        )
      except TimeoutException:
        self.trace("sale_info: 盒数确认后弹层仍可见，强制清理")
        self.browser.execute_script("""
          document.querySelectorAll('[class*="overlay-info"], .mask, .next-overlay-backdrop')
            .forEach(function (e) {
              if (e.getClientRects().length > 0) e.style.pointerEvents = 'none';
            });
        """)
      self.trace(f"sale_info: 盒数已确认={combined_value}")
      return True

    def close_box_editor():
      popup_xpath = (
        '//div[contains(@class,"sell-info") and contains(@class,"overlay-info") '
        'and not(contains(@style,"display: none"))]'
      )
      def closed():
        for ele in self.browser.find_elements(By.XPATH, popup_xpath):
          try:
            if ele.is_displayed():
              return False
          except StaleElementReferenceException:
            continue
        return True

      if closed():
        return
      # 1) Escape 让 Next 组件按自身逻辑收起
      try:
        ActionChains(self.browser).send_keys(Keys.ESCAPE).perform()
        WebDriverWait(self.browser, 5).until(lambda d: closed())
        self.trace("sale_info: 盒数弹层已按 Escape 关闭")
        return
      except TimeoutException:
        pass
      # 2) outside-click：点弹层外的空白处
      try:
        self.browser.execute_script("""
          (function () {
            var x = 4, y = 4;
            var t = document.elementFromPoint(x, y) || document.body;
            ['mousedown', 'mouseup', 'click'].forEach(function (name) {
              t.dispatchEvent(new MouseEvent(name, {
                bubbles: true, cancelable: true, clientX: x, clientY: y
              }));
            });
          })();
        """)
        WebDriverWait(self.browser, 5).until(lambda d: closed())
        self.trace("sale_info: 盒数弹层已按 outside-click 关闭")
        return
      except TimeoutException:
        pass
      # 3) 仍关不掉：取消浮层与遮罩的命中能力，保证后续步骤不被拦截
      self.browser.execute_script("""
        document.querySelectorAll('[class*="overlay-info"]').forEach(function (e) {
          if (e.getClientRects().length > 0) e.style.pointerEvents = 'none';
        });
        document.querySelectorAll('.mask, .next-overlay-backdrop').forEach(function (m) {
          if (m.getClientRects().length > 0) m.style.pointerEvents = 'none';
        });
      """)
      self.trace("sale_info: 盒数弹层无法关闭，已禁用其遮罩命中")

    overlay = self.driver.wait_for_element(overlay_xpath, 5)
    if overlay:
      self.trace("sale_info: 检测到盒数覆盖层，点击覆盖层打开填写面板")
      try:
        overlay.click()
      except Exception:
        self.browser.execute_script("arguments[0].click();", overlay)
    else:
      self.trace("sale_info: 未检测到覆盖层，直接点击盒数输入框")
      input_ele = self.driver.wait_for_element(box_input_xpath, 5)
      if input_ele:
        try:
          input_ele.click()
        except Exception:
          self.browser.execute_script("arguments[0].click();", input_ele)

    time.sleep(random.randint(1,3))

    def available_box_count_ui(_driver):
      for option in self.browser.find_elements(By.XPATH, combined_option_xpath):
        try:
          if option.is_displayed() and option.is_enabled():
            return 'combined', option
        except StaleElementReferenceException:
          continue
      for count_input in self.browser.find_elements(By.XPATH, popup_input_xpath):
        try:
          if count_input.is_displayed() and count_input.is_enabled():
            return 'legacy', count_input
        except StaleElementReferenceException:
          continue
      return False

    ui_mode, ui_element = WebDriverWait(self.browser, 10).until(available_box_count_ui)
    if ui_mode == 'combined':
      self.trace(f"sale_info: 检测到盒数直接选项，准备选择={combined_value}")
      try:
        ui_element.click()
      except Exception:
        self.browser.execute_script("arguments[0].click();", ui_element)
      time.sleep(random.randint(1,3))
      close_box_editor()
      time.sleep(random.randint(1,3))
      return confirm_box_count()

    self.trace(f"sale_info: 盒数填写面板已打开，先选择单位={unit_title}")
    if not self.driver.safe_click(unit_selector_xpath):
      raise RuntimeError("盒数单位下拉框未能打开，已中止当前商品上架")
    time.sleep(random.randint(1,3))
    if not self.driver.safe_click(unit_option_xpath):
      raise RuntimeError(f"盒数单位{unit_title}未能选中，已中止当前商品上架")
    time.sleep(random.randint(1,3))

    # Selecting a unit may replace the input; do not reuse ui_element.
    def available_count_input(_driver):
      for element in self.browser.find_elements(By.XPATH, popup_input_xpath):
        try:
          if element.is_displayed() and element.is_enabled():
            return element
        except StaleElementReferenceException:
          continue
      return False

    count_input = WebDriverWait(self.browser, 10).until(available_count_input)
    self.trace(f"sale_info: 单位已选择，准备填写数量={count}")
    self.browser.execute_script("arguments[0].scrollIntoView({block: 'center', inline: 'center'});", count_input)
    count_input.send_keys(Keys.CONTROL + 'a')
    count_input.send_keys(str(count))
    count_input.send_keys(Keys.TAB)
    time.sleep(random.randint(1,3))
    close_box_editor()
    time.sleep(random.randint(1,3))
    return confirm_box_count()

  @staticmethod
  def _sale_property_item_value(item):
    """Read the selected value from either the old or new Tmall option row."""
    for element in item.find_elements(By.XPATH, './/em[@title]'):
      value = (element.get_attribute('title') or element.text or '').strip()
      if value:
        return value
    for element in item.find_elements(By.XPATH, './/input[@value]'):
      value = (element.get_attribute('value') or '').strip()
      if value:
        return value
    text = (item.text or '').strip()
    return text.splitlines()[0].strip() if text else ''

  def prepare_prescription_sale_property(self):
    """Keep one usable prescription SKU across Tmall's two sale-prop layouts.

    Older pages render a single disabled row. Newer pages render several
    removable rows; retain ``标准装`` when present, otherwise ``1盒装``.
    """
    item_xpath = (
      '//div[@id="struct-saleProp"]'
      '//li[contains(@class,"sell-component-common-sale-props-option-item")]'
    )
    items = [item for item in self.browser.find_elements(By.XPATH, item_xpath) if item.is_displayed()]
    if len(items) <= 1:
      self.trace("sale_info: 检测到旧版单销售属性结构，无需删除规格")
      return True

    values = [(item, self._sale_property_item_value(item)) for item in items]
    target = next(
      (preferred for preferred in PRESCRIPTION_SALE_PROPERTY_PREFERRED
       if any(value == preferred for _, value in values)),
      '',
    )
    if not target:
      raise RuntimeError("处方商品销售属性缺少标准装或1盒装，已中止填写价格")

    self.trace(f"sale_info: 多销售属性结构，保留={target}并删除其他规格")
    while True:
      current_items = [item for item in self.browser.find_elements(By.XPATH, item_xpath) if item.is_displayed()]
      current_values = [
        (item, self._sale_property_item_value(item)) for item in current_items
      ]
      removable = next(
        ((item, value) for item, value in current_values if value != target),
        None,
      )
      if removable is None:
        break
      item, value = removable
      delete_buttons = item.find_elements(
        By.XPATH,
        './/button[contains(@class,"color-delete-icon") and not(@disabled)]',
      )
      if not delete_buttons:
        raise RuntimeError(
          f"处方商品销售属性 {value or '<空>'} 缺少可用删除按钮，已中止填写价格"
        )
      try:
        delete_buttons[-1].click()
      except Exception:
        self.browser.execute_script("arguments[0].click();", delete_buttons[-1])
      time.sleep(0.2)
    return True

  def open_include_product_drawer(self):
    self.close_guide_overlay()
    row_xpath = '//tr[contains(@class,"sku-table-row")]'
    cell_xpath = '//td[contains(@id,"skuCombineContent")]'
    trigger_xpath = f'{cell_xpath}//*[@aria-haspopup="true"]'
    button_xpath = '//td[contains(@id,"skuCombineContent")]//button'
    drawer_add_button_xpath = '//div[@class="next-drawer-body"]//button[contains(.,"添加")]'
    self.trace("sale_info: 等待SKU行出现，准备触发包含产品按钮")
    WebDriverWait(self.browser, 10).until(
      EC.visibility_of_element_located((By.XPATH, row_xpath))
    )
    cell = WebDriverWait(self.browser, 10).until(
      EC.presence_of_element_located((By.XPATH, cell_xpath))
    )
    self.browser.execute_script("arguments[0].scrollIntoView({block: 'center', inline: 'center'});", cell)
    cell_text = cell.text.strip()
    triggers = cell.find_elements(By.XPATH, './/*[@aria-haspopup="true"]')
    buttons = cell.find_elements(By.XPATH, './/button')
    self.trace(f"sale_info: 包含产品单元格文本={cell_text if cell_text else '空'}，触发器数量={len(triggers)}，按钮数量={len(buttons)}")

    clicked = False
    if triggers:
      self.trace("sale_info: 优先点击 aria-haspopup 触发器")
      try:
        triggers[0].click()
        clicked = True
      except Exception as e:
        self.trace(f"sale_info: 触发器普通点击失败，改用JS点击，异常={e}")
        try:
          self.browser.execute_script("arguments[0].click();", triggers[0])
          clicked = True
        except Exception as js_e:
          self.trace(f"sale_info: 触发器JS点击失败={js_e}")

    if not clicked and buttons:
      self.trace("sale_info: 触发器不可用，退回点击包含产品按钮")
      try:
        buttons[0].click()
        clicked = True
      except Exception as e:
        self.trace(f"sale_info: 按钮普通点击失败，改用JS点击，异常={e}")
        try:
          self.browser.execute_script("arguments[0].click();", buttons[0])
          clicked = True
        except Exception as js_e:
          self.trace(f"sale_info: 按钮JS点击失败={js_e}")

    if not clicked:
      self.trace("sale_info: 未找到可用按钮，尝试点击包含产品单元格本身")
      try:
        cell.click()
        clicked = True
      except Exception as e:
        self.trace(f"sale_info: 单元格普通点击失败，改用JS点击，异常={e}")
        self.browser.execute_script("arguments[0].click();", cell)
        clicked = True

    WebDriverWait(self.browser, 10).until(
      EC.visibility_of_element_located((By.XPATH, drawer_add_button_xpath))
    )
    self.trace("sale_info: 包含产品抽屉已成功打开")
    return True

  def has_include_product_control(self, layout):
    def identify(browser):
      cells = browser.find_elements(By.XPATH, '//tr[contains(@class,"sku-table-row")]//td[contains(@id,"skuCombineContent")]')
      if any(cell.is_displayed() for cell in cells):
        return 'present'
      headers = browser.find_elements(
        By.XPATH, '//*[@id="sale-card"]//*[self::th or @role="columnheader"][contains(normalize-space(.),"包含产品")]',
      )
      if layout == 'package' and not any(header.is_displayed() for header in headers):
        return 'absent'
      return False

    self.trace('sale_info: 检查当前SKU表是否提供包含产品栏')
    try:
      state = WebDriverWait(self.browser, 10, ignored_exceptions=(StaleElementReferenceException,)).until(identify)
    except TimeoutException as exc:
      raise RuntimeError('销售信息：包含产品栏未就绪，已中止当前商品上架') from exc
    if state == 'absent':
      self.trace('sale_info: 套餐布局未提供包含产品栏，跳过此步骤')
    return state == 'present'

  def has_include_product_value(self):
    cell_xpath = '//td[contains(@id,"skuCombineContent")]'
    text_xpath = f'{cell_xpath}//div[contains(@class,"products-title-text")]'
    WebDriverWait(self.browser, 10).until(
      EC.presence_of_element_located((By.XPATH, cell_xpath))
    )
    if self.driver.doesWebElementExist(text_xpath):
      text = self.browser.find_element(By.XPATH, text_xpath).text.strip()
      self.trace(f"sale_info: 当前包含产品文本={text}")
      if text and text not in ('请选择', '去填写'):
        return True
    self.trace("sale_info: 当前包含产品单元格无 products-title-text")
    return False

  def basic_info(self, df, productData):
    id= df['商品编码']
    title = df['商品名称']
    if not self.upload_images(productData):
      return False
    self.driver.clickBlankArea()
    time.sleep(1)
    self.browser.find_element(By.XPATH, '//div[@id="struct-title"]//input').click()
    self.browser.find_element(By.XPATH, '//div[@id="struct-title"]//input').send_keys(title)
    self.driver.element_blur()
    time.sleep(1)
    return True

  def sale_property_layout(self):
    def identify(browser):
      boxes = browser.find_elements(By.XPATH, '//div[@id="struct-saleProp"]//input[contains(@placeholder,"盒数")]')
      if any(element.is_displayed() for element in boxes):
        return 'measurement'
      items = browser.find_elements(
        By.XPATH, '//div[@id="struct-saleProp"]//li[contains(@class,"sell-component-common-sale-props-option-item")]',
      )
      values = [self._sale_property_item_value(item) for item in items if item.is_displayed()]
      if values:
        if not all(values):
          return False
        if not any(value in PRESCRIPTION_SALE_PROPERTY_PREFERRED for value in values):
          raise RuntimeError('套餐类型缺少标准装或1盒装，已中止填写价格')
        return 'package'
      for section in browser.find_elements(By.XPATH, '//div[@id="struct-saleProp"]'):
        if not section.is_displayed() or '套餐类型' not in section.text:
          continue
        controls = section.find_elements(
          By.XPATH, './/*[contains(concat(" ",normalize-space(@class)," ")," next-select-single ")]',
        )
        selected = [self._sale_property_item_value(control) for control in controls if control.is_displayed()]
        if selected and not all(selected):
          return False
        if len(selected) == 1 and selected[0] in PRESCRIPTION_SALE_PROPERTY_PREFERRED:
          return 'package'
        if selected:
          raise RuntimeError('套餐类型未确认是单个标准装或1盒装，已中止填写价格')
      return False

    try:
      return WebDriverWait(self.browser, 10, ignored_exceptions=(StaleElementReferenceException,)).until(identify)
    except TimeoutException as exc:
      raise RuntimeError('销售信息：未识别到可用的盒数控件或套餐类型，已中止填写价格') from exc

  def click_sale_control(self, xpath, step, timeout=10, *, scroll=True):
    last_reason = '未找到匹配元素'

    def click_visible_control(browser):
      nonlocal last_reason
      elements = browser.find_elements(By.XPATH, xpath)
      last_reason = '匹配元素均隐藏' if elements else '未找到匹配元素'
      for element in elements:
        if not element.is_displayed():
          continue
        if not element.is_enabled():
          last_reason = '首个可见元素被禁用'
          continue
        if scroll:
          browser.execute_script(
            "arguments[0].scrollIntoView({behavior:'instant', block:'center', inline:'center'});",
            element,
          )
        try:
          element.click()
          return True
        except ElementClickInterceptedException as exc:
          head = exc.msg.splitlines()[0] if exc.msg else ''
          last_reason = f'被mask遮挡，改用JS点击；{type(exc).__name__}: {head}'
          try:
            browser.execute_script("arguments[0].click();", element)
            return True
          except Exception as js_exc:
            last_reason = f'JS点击也失败：{js_exc}'
        except (NoSuchElementException, StaleElementReferenceException) as exc:
          head = exc.msg.splitlines()[0] if exc.msg else ''
          last_reason = f'{type(exc).__name__}: {head}'
      return False

    try:
      return WebDriverWait(
        self.browser, timeout,
        ignored_exceptions=(NoSuchElementException, StaleElementReferenceException, ElementClickInterceptedException),
      ).until(click_visible_control)
    except TimeoutException as exc:
      raise RuntimeError(
        f'销售信息：{step}失败，控件未就绪或被遮挡（原因={last_reason}；定位={xpath}）'
      ) from exc

  def sale_info(self, df):
    id = df['商品编码']
    type = df['类型']
    barcode = df['条码']
    price = df['价格']
    self.trace(f"sale_info: 开始填写销售信息，商品编码={id}，类型={type}，条码={barcode}，价格={price}")
    self.browser.execute_script('window.scrollBy(0,300);')
    self.trace("sale_info: 准备定位销售信息模块 sale-card")
    element = self.browser.find_element(By.XPATH, '//div[@id="sale-card"]')
    self.browser.execute_script("arguments[0].scrollIntoView({block: 'center',behavior: 'instant', inline: 'center'});", element)
    self.trace("sale_info: 已滚动到销售信息模块")
    layout = 'package' if '处方' in type else self.sale_property_layout()
    self.trace(f"sale_info: 销售属性布局={layout}")
    if layout == 'measurement':
      self.trace("sale_info: 非处方商品，准备选择销售属性")
      # self.driver.find_element('//div[@id="struct-saleProp"]//span[@class="next-select-trigger-search"]//input').click()
      # time.sleep(random.randint(1,3))
      # self.driver.find_element('//div[@class="sell-o-select-options"]//div[@class="options-item"][1]').click()
      self.click_sale_control('//div[@id="sale-card"]//div[@id="struct-saleProp"]//span[contains(@class,"next-select-single")]', '打开销售属性下拉框')
      time.sleep(1)
      self.trace("sale_info: 销售属性下拉已打开，准备选择第一个选项")
      self.click_sale_control(
        '//div[contains(concat(" ",normalize-space(@class)," ")," sell-o-select-options ")]'
        '//div[contains(concat(" ",normalize-space(@class)," ")," options-item ")]',
        '选择首个销售属性', scroll=False,
      )
      self.trace("sale_info: 销售属性第一个选项已选择")
      # self.driver.find_element('//div[@id="sale-card"]//div[@id="struct-saleProp"]//div[contains(@class,"sell-measurement-sale-props-item")]//div[@class="overlay"]').click()
      # time.sleep(1)
      # self.driver.find_element('//div[@class="sell-info overlay-info"]//input').send_keys('1')
      # self.driver.find_element('//div[@class="sell-info overlay-info"]//span[contains(@class,"next-select-single")]').click()
      # time.sleep(random.randint(1,3))
      # self.driver.find_element('//div[@class="sell-o-select-options"]//div[@class="options-item" and @title="盒"]').click()
      # self.driver.clickBlankArea()
      self.select_box_count('1', '盒')
      self.trace("sale_info: 1盒已选择")
    else:
      self.trace("sale_info: 套餐类型布局，沿用已有标准装或1盒装，不填写盒数")
      self.prepare_prescription_sale_property()
    time.sleep(1)
    self.trace("sale_info: 准备填写销售属性备注")
    self.safe_input('//div[@id="struct-saleProp"]//input[@placeholder="备注(可选)"]', '【正品保障】')
    time.sleep(random.randint(1,3))
    self.trace("sale_info: 销售属性备注填写完成")
    self.trace("sale_info: 准备填写 SKU 价格")
    self.safe_input('//tr[contains(@class,"sku-table-row")]//td[contains(@id,"-skuPrice")]//input', str(price))
    time.sleep(random.randint(1,3))
    self.trace("sale_info: SKU 价格填写完成")
    self.trace("sale_info: 准备填写 SKU 商家编码")
    self.safe_input('//tr[contains(@class,"sku-table-row")]//td[contains(@id,"-skuOuterId")]//input', str(id))
    time.sleep(random.randint(1,3))
    self.trace("sale_info: SKU 商家编码填写完成")
    self.trace("sale_info: 准备填写 SKU 数量(库存)")
    stock_val = '1' if INSTANT_SHELF else '0'
    for ele in self.browser.find_elements(By.XPATH,'//tr[contains(@class,"sku-table-row")]//td[contains(@id,"-skuStock")]//input'):
      ele.send_keys(Keys.CONTROL + 'a')
      ele.send_keys(stock_val)
    time.sleep(random.randint(1, 3))
    self.trace("sale_info: SKU 数量填写完成")

    if not '处方' in type and self.has_include_product_control(layout):
        if self.has_include_product_value():
            self.trace("sale_info: 包含产品已有值，跳过打开包含产品模块")
        else:
            self.trace("sale_info: 包含产品为空，准备打开包含产品抽屉")
            self.open_include_product_drawer()
            time.sleep(random.randint(1,3))
            self.trace("sale_info: 包含产品抽屉已打开，准备点击添加")
            self.driver.find_element('//div[@class="next-drawer-body"]//button[contains(.,"添加")]').click()
            time.sleep(random.randint(1,3))
            self.trace(f"sale_info: 准备输入包含产品条码={barcode}")
            self.driver.find_element('//div[@class="next-drawer-body"]//input[@placeholder="请输入条形码或关键词"]').send_keys(barcode)
            self.trace("sale_info: 条码已输入，等待包含产品搜索结果")
            WebDriverWait(self.browser, 20).until(EC.visibility_of_element_located((By.XPATH, f'//div[@class="sell-component-o-sku-combine-table-select-popup"]//div[@class="item-block"][1]//div[@class="barcode" and contains(.,"{barcode}")]')))
            time.sleep(1)
            self.trace("sale_info: 包含产品搜索结果已出现，准备选择第一项")
            self.driver.find_element('//div[@class="sell-component-o-sku-combine-table-select-popup"]//div[@class="item-block"][1]').click()
            time.sleep(random.randint(1,3))
            self.trace("sale_info: 包含产品已选择，准备确定")
            self.driver.find_element('//div[@class="next-drawer-body"]//button[contains(.,"确定")]').click()
            time.sleep(random.randint(1,3))
            self.trace("sale_info: 包含产品确定完成")
    self.trace("sale_info: 准备填写一口价")
    self.safe_input('//div[@id="struct-price"]//input', str(price))
    time.sleep(random.randint(1,3))
    self.trace("sale_info: 一口价填写完成")
    self.trace("sale_info: 准备填写商品级商家编码")
    self.safe_input('//div[@id="struct-outerId"]//input', str(id))
    time.sleep(random.randint(1,3))
    self.trace("sale_info: 商品级商家编码填写完成")
    self.trace("sale_info: 准备选择拍下减库存")
    kucunEle =self.browser.find_element(By.XPATH,'//div[@id="struct-tmallSubStock"]//span[.="拍下减库存" and @class="radio-item"]//input')
    self.browser.execute_script("arguments[0].click();", kucunEle)
    # 上架方式开关（全局常量 INSTANT_SHELF）
    shelf_mode = '立刻上架' if INSTANT_SHELF else '放入仓库'
    self.trace(f"sale_info: 准备选择上架时间={shelf_mode}")
    try:
      self.browser.execute_script(
        "arguments[0].scrollIntoView({block:'center'});",
        self.browser.find_element(By.XPATH, '//div[@id="struct-shelfTime"]')
      )
      time.sleep(1)
      radio_items = self.browser.find_elements(
        By.XPATH, '//div[@id="struct-shelfTime"]//span[contains(@class,"radio-item")]'
      )
      target = None
      for item in radio_items:
        if shelf_mode in (item.text or ''):
          target = item
          break
      if target is None:
        self.trace(f"sale_info: 未找到上架方式选项={shelf_mode}，跳过")
      else:
        inp = target.find_element(By.XPATH, './/input[@type="radio"]')
        if inp.get_attribute('aria-checked') != 'true':
          self.browser.execute_script("arguments[0].click();", inp)
        time.sleep(random.randint(1, 3))
        self.trace(f"sale_info: 上架时间已选择={shelf_mode}")
    except Exception as exc:
      self.trace(f"sale_info: 选择上架时间失败(可忽略)={exc}")

    time.sleep(random.randint(1,3))
    self.trace("sale_info: 销售信息填写完成")
    return True

  def transfer_info(self, df):
    element = self.browser.find_element(By.XPATH, '//div[@id="deliver-card"]')
    self.browser.execute_script("arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});", element)
    if self.driver.doesWebElementExist('//div[@id="struct-tmExtractWay"]//input[@type="checkbox" and @value="2" and @aria-checked="false"]'):
      youjiEle = self.browser.find_element(By.XPATH,'//div[@id="struct-tmExtractWay"]//input[@type="checkbox" and @value="2" and @aria-checked="false"]')
      self.browser.execute_script("arguments[0].click();", youjiEle)
    time.sleep(1)
    self.browser.execute_script('document.evaluate(\'//div[@id="struct-tmExtractWay"]//span[.="买家承担运费"]/parent::*//input\',document).iterateNext().click()')
    time.sleep(random.randint(1,3))
    self.browser.execute_script('document.evaluate(\'//div[@id="struct-tmExtractWay"]//span[.="使用运费模板"]/parent::*//input\',document).iterateNext().click()')
    time.sleep(random.randint(1,3))
    kuaidiElement = self.browser.find_element(By.XPATH,'//div[@id="struct-tmExtractWay"]//span[@class="next-select-trigger-search"]//input[@role="combobox"]')
    self.browser.execute_script('arguments[0].click()', kuaidiElement)
    self.driver.find_element('//ul[@role="listbox"]//li[@title="快递"]').click()
    time.sleep(1)
    if self.driver.doesWebElementExist('//div[@id="deliver-card"]//span[@class="action-btns" and .="展开"]'):
      expend_ele = self.browser.find_element(By.XPATH, '//div[@id="deliver-card"]//span[@class="action-btns" and .="展开"]')
      self.browser.execute_script("arguments[0].click();", expend_ele)
    time.sleep(random.randint(1,3))
    self.driver.find_element('//div[@id="struct-itemVolume"]//input').send_keys('0.01')
    self.driver.find_element('//div[@id="struct-itemWeight"]//input').send_keys('0.01')
    return True


  def image_info(self, df):
    self.trace("image_info: 开始填写图片信息")
    # 清掉 sale_info/transfer_info 阶段残留的浮层（如盒数面板 mask），
    # 否则会拦截导购图 image-empty 的点击。
    self.driver.clickBlankArea()
    time.sleep(1)
    element = self.browser.find_element(By.XPATH, '//div[@id="desc-card"]')
    self.browser.execute_script("arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});", element)
    id = df['商品编码']
    image_first = self.image_list[0]
    image_first = image_first.split('.')[0]
    self.browser.execute_script('window.scrollBy(0,1500);')
    self.trace(f"image_info: 准备选择导购图，素材={image_first}")
    guide = self.driver.find_element('//div[@id="struct-guideImageGroup"]//div[@class="image-empty"]')
    try:
      guide.click()
    except ElementClickInterceptedException as exc:
      head = exc.msg.splitlines()[0] if exc.msg else ''
      self.trace(f"image_info: 导购图点击被遮挡，改用JS点击: {head}")
      self.browser.execute_script("arguments[0].click();", guide)
    self.trace("image_info: 导购图弹窗已触发，等待 image-v2 iframe")
    image_frame = WebDriverWait(self.browser, 30).until(EC.presence_of_element_located((By.XPATH, '//iframe[@id="image-v2"]')))
    self.browser.switch_to.frame(image_frame)
    self.trace("image_info: 已切入导购图 iframe")
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//*[@id="container" or @id="ice-container"]')))
    time.sleep(random.randint(1, 2))
    self.trace("image_info: 导购图 iframe 容器已加载，准备搜索素材")
    self.driver.find_element('//input[@role="searchbox"] | //div[@id="container"]//div[contains(@class,"key") and contains(@class,"filter")]//input').send_keys(image_first)
    time.sleep(random.randint(1, 2))
    ActionChains(self.browser).send_keys(Keys.ENTER).perform()
    self.trace(f"image_info: 已提交导购图搜索，等待结果={image_first}")
    WebDriverWait(self.browser, 10).until(EC.visibility_of_element_located((By.XPATH, f'//div[@id="items"]/div[contains(.,"{image_first}")] | //div[@id="sucai_tu_selector_scrollMain"]/div[contains(.,"{image_first}")]')))
    time.sleep(random.randint(1, 2))
    self.trace("image_info: 导购图搜索结果已出现，准备点击素材")
    self.driver.find_element(f'//div[@id="items"]/div[contains(.,"{image_first}")] | //div[@id="sucai_tu_selector_scrollMain"]/div[contains(.,"{image_first}")]').click()
    time.sleep(random.randint(1, 2))
    confirm_buttons = self.browser.find_elements(By.XPATH, '//button[contains(.,"确定")]')
    if confirm_buttons:
      self.trace("image_info: 导购图弹窗检测到确定按钮，准备确认")
      self.browser.execute_script("arguments[0].click();", confirm_buttons[-1])
      time.sleep(random.randint(1, 2))
    else:
      self.trace("image_info: 导购图弹窗未检测到确定按钮，按点击素材即选中处理")
    self.browser.switch_to.default_content()
    self.trace("image_info: 已切回主页面，等待导购图弹窗关闭")
    WebDriverWait(self.browser, 20).until(EC.invisibility_of_element_located((By.XPATH, '//div[@id="images-v2-media-popup-content"]')))
    time.sleep(random.randint(1, 2))
    # 宝贝详情
    self.trace("image_info: 准备打开宝贝详情图片弹窗")
    self.driver.find_element('//div[@id="struct-descRepublicOfSell"]//div[@data-type="pic"]').click()
    baby_frame = self.browser.find_element(By.XPATH, '//div[@role="dialog"]//iframe')
    self.browser.switch_to.frame(baby_frame)
    self.trace("image_info: 已切入宝贝详情 iframe")
    WebDriverWait(self.browser, 10).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="ice-container"]')))
    for image in self.image_list:
      image = image.split('.')[0]
      self.trace(f"image_info: 宝贝详情准备搜索素材={image}")
      self.driver.find_element('//div[@id="ice-container"]//input[@role="searchbox"]').send_keys(Keys.CONTROL+'a')
      self.driver.find_element('//div[@id="ice-container"]//input[@role="searchbox"]').send_keys(image)
      time.sleep(random.randint(1, 2))
      ActionChains(self.browser).send_keys(Keys.ENTER).perform()
      self.trace(f"image_info: 宝贝详情已提交搜索，等待结果={image}")
      WebDriverWait(self.browser, 10).until(EC.visibility_of_element_located((By.XPATH, f'//div[@id="sucai_tu_selector_scrollMain"]/div[1][contains(.,"{image}")]')))
      # self.driver.find_element(f'//div[@id="sucai_tu_selector_scrollMain"]//div[@id="items"]/div[contains(.,"{image}")]//input[@type="checkbox"]').click()
      time.sleep(random.randint(1, 2))
      checkbox_ele = self.browser.find_element( By.XPATH, f'//div[@id="sucai_tu_selector_scrollMain"]/div[1][contains(.,"{image}")]//input[@type="checkbox"]')
      self.browser.execute_script("arguments[0].click();", checkbox_ele)
      self.trace(f"image_info: 宝贝详情已勾选素材={image}")
      time.sleep(random.randint(1, 2))
    self.trace("image_info: 宝贝详情素材勾选完成，准备点击确定")
    self.driver.find_element('//div[@id="ice-container"]//button[contains(.,"确定")]').click()
    self.browser.switch_to.default_content()
    self.trace("image_info: 图片信息填写完成")
    return True

  def submit(self):
    print("准备提交")
    self.driver.find_element('//button[@_id="button-submit"]').click()
    wait_time = 15
    while wait_time > 0:
      if 'success' in self.browser.current_url:
        print("提交成功")
        return True
      if self.driver.doesWebElementExist('//div[@role="dialog" and @label="风险确认"]'):
         self.driver.find_element('//div[@role="dialog" and @label="风险确认"]//button[contains(.,"确认提交")]').click()
      wait_time -= 1
      time.sleep(1)
    time.sleep(10)
    return False

  def _random_page_wait(self):
        time.sleep(random.randint(1, 3))

  def _submit_category_search(self, text, *, random_wait=False):
        previous_result = self._find_result_container()
        search_input = self.browser.find_element(By.XPATH, SEARCH_INPUT_XPATH)
        search_input.click()
        if random_wait:
          self._random_page_wait()
        search_input.send_keys(Keys.CONTROL + 'a')
        if random_wait:
          self._random_page_wait()
        search_input.send_keys(text)
        if random_wait:
          self._random_page_wait()
        self.browser.execute_script(INSTALL_CATEGORY_SEARCH_OBSERVER_SCRIPT, previous_result)
        if random_wait:
          self._random_page_wait()
        self.browser.find_element(By.XPATH, SEARCH_BUTTON_XPATH).click()
        if random_wait:
          self._random_page_wait()
        stable_signature = None
        stable_polls = 0

        def fresh_terminal_result(_driver):
          nonlocal stable_signature, stable_polls
          result = self._find_result_container()
          signature = self._category_result_signature(result)
          if signature is None:
            stable_signature = None
            stable_polls = 0
            return False
          if self._category_result_is_loading(result):
            stable_signature = None
            stable_polls = 0
            return False
          if not self._category_result_is_terminal():
            stable_signature = None
            stable_polls = 0
            return False
          if signature == stable_signature:
            stable_polls += 1
          else:
            stable_signature = signature
            stable_polls = 1
          return result if stable_polls >= 2 else False

        WebDriverWait(self.browser, CATEGORY_SEARCH_TIMEOUT).until(
            fresh_terminal_result,
            f"条码 {text!r} 搜索 {CATEGORY_SEARCH_TIMEOUT}s 未得到稳定结果；url={self.browser.current_url}",
        )
        if random_wait:
          self._random_page_wait()

  def _category_result_mutation_version(self):
        version = self.browser.execute_script(CATEGORY_SEARCH_MUTATION_VERSION_SCRIPT)
        return version if isinstance(version, int) else -1

  def _find_result_container(self):
        results = self.browser.find_elements(By.XPATH, RESULT_CONTAINER_XPATH)
        return results[0] if results else None

  def _category_result_signature(self, result):
        if result is None:
          return None
        try:
          return (
            getattr(result, 'id', None),
            result.get_attribute('class') or '',
            result.get_attribute('innerHTML') or '',
            result.text or '',
          )
        except StaleElementReferenceException:
          return None

  def _category_result_is_loading(self, result):
        try:
          if (result.get_attribute('aria-busy') or '').lower() == 'true':
            return True
          class_tokens = (result.get_attribute('class') or '').lower().split()
          if 'next-loading-show' in class_tokens:
            return True
          active_elements = self.browser.find_elements(By.XPATH, ACTIVE_LOADING_XPATH)
          return any(element.is_displayed() for element in active_elements)
        except StaleElementReferenceException:
          return True

  def _category_result_is_terminal(self):
        return any(self.browser.find_elements(By.XPATH, xpath) for xpath in (
          SPU_RESULT_XPATH,
          PRODUCT_CARD_XPATH,
          EMPTY_VIEW_XPATH,
        ))

  def _find_spu_result(self):
        results = self.browser.find_elements(By.XPATH, SPU_RESULT_XPATH)
        return results[0] if results else None

  def _wait_next_enabled(self, timeout=60):
        try:
          return WebDriverWait(self.browser, timeout).until(
            EC.element_to_be_clickable((By.XPATH, NEXT_BUTTON_XPATH))
          )
        except TimeoutException:
          return None

  def _click_next(self, button=None):
        if button is None:
          button = self.browser.find_element(By.XPATH, NEXT_BUTTON_XPATH)
        button.click()

  def _fallback_search(self, df):
        query = normalized_search.build_fallback_query(
          df.get('商品名称'),
          df.get('规格'),
        )
        if not query:
          self.error_message = '备用搜索条件为空：商品名称和规格均为空'
          self.trace('fallback_search: 商品名称和规格均为空，停止备用搜索')
          return False

        try:
          self._submit_category_search(query, random_wait=True)
        except (TimeoutException, WebDriverException) as exc:
          self.error_message = '备用搜索失败：未获得新的稳定搜索结果'
          self.trace(f'fallback_search: 搜索提交失败: {exc}')
          return False

        try:
          cards = self.browser.find_elements(By.XPATH, PRODUCT_CARD_XPATH)
        except WebDriverException as exc:
          self.error_message = '备用搜索失败：无法读取标品卡片'
          self.trace(f'fallback_search: 标品卡片读取失败: {exc}')
          return False

        titled_cards = []
        for card in cards:
          try:
            title_elements = card.find_elements(
              By.XPATH,
              './/div[contains(@class,"card-title")]',
            )
            title = (title_elements[0].text or '').strip() if title_elements else ''
          except (StaleElementReferenceException, WebDriverException):
            continue
          if title:
            titled_cards.append((card, title))

        if not titled_cards:
          self.error_message = '备用搜索未找到带标题的标品卡片'
          self.trace('fallback_search: 搜索结果中没有带标题的标品卡片')
          return False

        try:
          source_product = normalized_search.normalize_title(query)
        except Exception as exc:
          self.error_message = '备用搜索源商品标准化失败'
          self.trace(f'fallback_search: 源商品标准化失败: {exc}')
          return False

        matched_card = None
        matched_title = ''
        for card, title in titled_cards:
          try:
            candidate_product = normalized_search.normalize_title(title)
          except Exception as exc:
            self.error_message = f'备用搜索候选商品标准化失败：{title}'
            self.trace(f'fallback_search: 候选商品标准化失败 title={title}: {exc}')
            return False
          if normalized_search.is_strict_match(source_product, candidate_product):
            matched_card = card
            matched_title = title
            break

        if matched_card is None:
          self.error_message = '备用搜索未找到品牌、通用名和规格完全一致的标品'
          self.trace('fallback_search: 没有严格匹配的标品')
          return False

        try:
          labels = matched_card.find_elements(
            By.XPATH,
            './/label[contains(@class,"next-checkbox-wrapper")]',
          )
          if not labels:
            labels = matched_card.find_elements(
              By.XPATH,
              './/label[contains(@class,"next-radio-wrapper")]',
            )
          if not labels:
            self.error_message = '备用搜索标品不存在'
            self.trace(f'fallback_search: 备用搜索标品不存在 title={matched_title}')
            return False
          label = labels[0]
          self.browser.execute_script(
            "arguments[0].scrollIntoView({block: 'center', inline: 'center'});",
            label,
          )
          self._random_page_wait()
          self.browser.execute_script('arguments[0].click();', label)
          self._random_page_wait()
        except Exception as exc:
          self.error_message = '备用搜索标品选择失败'
          self.trace(f'fallback_search: 严格匹配卡片选择失败 title={matched_title}: {exc}')
          return False

        try:
          next_button = self._wait_next_enabled(timeout=5)
        except WebDriverException as exc:
          self.error_message = '备用搜索确认失败：下一步按钮未启用'
          self.trace(f'fallback_search: 等待下一步按钮失败: {exc}')
          return False
        if next_button is None:
          self.error_message = '备用搜索确认失败：下一步按钮未启用'
          self.trace('fallback_search: 选择标品后下一步按钮未启用')
          return False
        self._random_page_wait()

        try:
          self._click_next(next_button)
          self._random_page_wait()
        except Exception as exc:
          self.error_message = '备用搜索确认失败：无法点击下一步'
          self.trace(f'fallback_search: 点击下一步失败: {exc}')
          return False
        return True

  def _wait_for_category_search(self, timeout=CATEGORY_SEARCH_TIMEOUT):
        opened_search = False
        search_visible = EC.visibility_of_element_located((By.XPATH, SEARCH_INPUT_XPATH))

        def ready(browser):
          nonlocal opened_search
          try:
            if search_box := search_visible(browser):
              return search_box
          except NoSuchElementException:
            pass
          if opened_search:
            return False

          url = urlsplit(browser.current_url)
          if (url.scheme, url.netloc, url.path) != ("https", "sell.publish.tmall.com", "/tmall/ai/category.htm"):
            return False
          for button in browser.find_elements(By.XPATH, SEARCH_ENTRY_XPATH):
            try:
              if not (button.is_displayed() and button.is_enabled()):
                continue
              button.click()
            except (ElementClickInterceptedException, ElementNotInteractableException, StaleElementReferenceException):
              continue
            opened_search = True
            self.trace("商品发布入口：已开启搜索发品，等待类目搜索框")
            break
          return False

        try:
          return WebDriverWait(self.browser, timeout).until(ready)
        except TimeoutException as exc:
          context = "已开启搜索发品，但" if opened_search else ""
          raise TimeoutException(f"类目搜索页：{context}搜索框 {timeout:g}s 未出现") from exc

  def search(self, df):
        self.browser.get(CATEGORY_URL)
        if self.driver.isAlertPersent():
          self.browser.switch_to.alert.accept()
        self.browser.execute_script('window.onbeforeunload = function() {};')
        self._wait_for_category_search()
        barcode = df['条码']

        time.sleep(1)
        if(self.driver.doesWebElementExist('//*[@id="driver-popover-item"]')): 
          self.browser.find_element(By.XPATH, '//button[@class="driver-close-btn"]').click()
        time.sleep(1)
        try:
          self._submit_category_search(barcode)
        except (TimeoutException, WebDriverException) as exc:
          self.error_message = f"条码搜索失败：{barcode} 未获得稳定类目结果（{type(exc).__name__}）"
          self.trace(self.error_message)
          return self._fallback_search(df)
        spu_result = self._find_spu_result()
        if spu_result is None:
          return self._fallback_search(df)
        class_tokens = (spu_result.get_attribute('class') or '').split()
        if 'readonly' in class_tokens:
          return self._fallback_search(df)
        next_button = self._wait_next_enabled(timeout=5)
        if next_button is None:
          return self._fallback_search(df)
        self._click_next(next_button)
        return True

  def upload_images(self, productData):
    self.trace("upload_images: 开始上传主图")
    self.image_list = []
    images = productData['images']
    productCode = productData['product']['productCode']
    is_rx = productData.get('product', {}).get('isRX', False)
    itemImgs = (
        base.getItemImages(images, True)
        if is_rx
        else base.getItemImages(images)
    )
    self.close_guide_overlay()
    self.trace("upload_images: 准备打开主图素材弹窗")
    if not self.driver.safe_click('//div[@class="image-list"]//div[@class="drag-item"]'):
      raise RuntimeError("主图：未找到主图缩略图(drag-item)，无法打开素材弹窗")
    try:
      WebDriverWait(self.browser, 60).until(
          EC.visibility_of_element_located((By.XPATH, '//div[@id="images-v2-media-popup-content"]')),
          f"主图：点击缩略图后 60s 未出现素材弹窗；url={self.browser.current_url}",
      )
    except (TimeoutException, WebDriverException) as exc:
      self.trace(f"upload_images: 弹窗诊断 url={self.browser.current_url} "
                 f"title={self.browser.title} type={type(exc).__name__} msg={getattr(exc, 'msg', None)!r}")
      raise RuntimeError(f"主图：素材弹窗未打开（{type(exc).__name__}）") from exc
    self.trace("upload_images: 主图素材弹窗已打开，准备切入 mainImagesGroup iframe")
    self.browser.switch_to.frame('mainImagesGroup')
    self.trace("upload_images: 已切入主图上传 iframe，准备点击本地上传")
    self.driver.find_element('//div[@id="sucai-tu-selector"]//button[.="本地上传"]').click()
    self.trace("upload_images: 已点击本地上传，准备关闭系统文件选择框")
    self.close_native_file_dialog()
    self.trace("upload_images: 系统文件选择框已处理，准备逐张上传")
    itemImgs = itemImgs[:5]
    for index, image in  enumerate(itemImgs):
      try:
        image_url = f'{productCode}-{index+1}.jpg'
        self.trace(f"upload_images: 开始下载并上传第 {index + 1} 张主图={image_url}")
        filePath = base.downloadImgByUrl(image, image_url)
        upload_input = self._wait_for_upload_input(timeout=30)
        self.trace(f"upload_images: 第 {index + 1} 张主图 file input 已就绪")
        time.sleep(random.randint(1,3))
        self.trace(f"upload_images: 准备写入文件路径到 file input={filePath}")
        upload_input.send_keys(filePath)
        self.trace(f"upload_images: 文件路径已提交，等待上传控件恢复={image_url}")
        time.sleep(random.randint(1,3))
        self._wait_for_reusable_upload_input(upload_input, timeout=60)
        time.sleep(random.randint(1,3))
        self.image_list.append(image_url)
        self.trace(f"upload_images: 主图上传完成={image_url}")
      except Exception as e:
        self.trace(f"upload_images: 主图上传失败={e}")
        return False
    self.trace("upload_images: 等待本地上传完成按钮")
    complete_button = WebDriverWait(self.browser, 60).until(
      EC.element_to_be_clickable((By.XPATH, MAIN_IMAGE_UPLOAD_DONE_XPATH))
    )
    complete_button.click()
    self.trace("upload_images: 本地上传完成，准备搜索并勾选素材")
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="sucai_tu_selector_scrollWrap"]')))
    for image in self.image_list:
      image = image.split('.')[0]
      self.trace(f"upload_images: 准备搜索主图素材={image}")
      self.driver.find_element('//div[@id="ice-container"]//input[@role="searchbox"]').send_keys(Keys.CONTROL+'a')
      self.driver.find_element('//div[@id="ice-container"]//input[@role="searchbox"]').send_keys(image)
      time.sleep(1) # 等待输入完成后再发送 Enter 键
      ActionChains(self.browser).send_keys(Keys.ENTER).perform()
      self.trace(f"upload_images: 已提交主图素材搜索，等待结果={image}")
      WebDriverWait(self.browser, 10).until(EC.visibility_of_element_located((By.XPATH, f'//div[@id="sucai_tu_selector_scrollMain"]/div[1][contains(.,"{image}")]')))
      time.sleep(1)
      checkbox_ele = self.browser.find_element( By.XPATH, f'//div[@id="sucai_tu_selector_scrollMain"]/div[1][contains(.,"{image}")]//input[@type="checkbox"]')
      self.browser.execute_script("arguments[0].click();", checkbox_ele)
      self.trace(f"upload_images: 已勾选主图素材={image}")
      time.sleep(1)
    self.browser.switch_to.default_content()
    self.trace("upload_images: 主图上传流程完成，已切回主页面")
    return True

def main(argv=None):
  from modules.runtime import Runtime
  import argparse
  import json

  parser = argparse.ArgumentParser(description="天猫极致建品（独立环境）")
  parser.add_argument('--input', help='任务参数 JSON 文件（含 Excel、工作目录和登录参数）')
  parser.add_argument('--excelPath', help='商品 Excel 路径')
  parser.add_argument('--workDir', help='工作目录（结果 Excel 与 result.json 写入此处）')
  parser.add_argument('--output', help='结果 JSON，优先于 RPA_OUTPUT_FILE')
  parser.add_argument('--login-only', action='store_true', help='完成千牛工作台登录后退出，无需 Excel')
  args = parser.parse_args(argv)

  # 平台执行时 Agent 注入 RPA_INPUT_FILE；命令行 --input 仍可覆盖
  input_file = args.input or os.getenv('RPA_INPUT_FILE')
  excel_path, work_dir = args.excelPath, args.workDir
  cfg = {}
  if input_file:
      cfg = json.loads(Path(input_file).read_text(encoding='utf-8-sig'))
      excel_path = excel_path or cfg.get('excelPath')
      work_dir = work_dir or cfg.get('workDir')

  if not excel_path and not args.login_only:
      frozen = getattr(sys, 'frozen', False)
      base_dir = Path(sys.executable if frozen else __file__).resolve().parent
      search_dirs = [base_dir, base_dir.parent]
      if not frozen:
          search_dirs.extend(base_dir.parents[2:3])  # 源码位于 processes/tmall_sale/src
      search_dirs.append(Path.cwd())
      for directory in search_dirs:
          candidate = directory / 'data' / 'tmall.xlsx'
          if candidate.is_file():
              excel_path = str(candidate)
              break

  work = Path(work_dir or (Path(excel_path).resolve().parent if excel_path else Path.cwd()))
  runtime = Runtime(work, output=args.output)
  tmall = None
  try:
      cfg = profiles.apply_login_config(cfg)
      if not args.login_only and (not excel_path or not Path(excel_path).is_file()):
          target = excel_path or 'data/tmall.xlsx'
          raise FileNotFoundError(f'找不到商品 Excel：{target}。请用 --excelPath 指定表格的完整路径。')
      tmall = TmallShelve(excel_path, str(work), login_settings=LoginSettings.from_input(cfg))
      if args.login_only:
          tmall.login()
          result = runtime.complete([])
      else:
          result = runtime.complete(tmall.start(runtime))
  except Exception as e:
      code = getattr(e, "code", "PROCESS_FAILED")
      print(f'进程异常: {e}')
      print(traceback.format_exc())
      result = runtime.complete([], code)
  finally:
      if tmall and getattr(tmall, 'browser', None):
          try:
              tmall.browser.quit()
          except Exception:
              pass
  return 0 if result["status"] == "SUCCEEDED" else 1


if __name__ == '__main__':
  raise SystemExit(main())
