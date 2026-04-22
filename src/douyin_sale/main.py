"""
DyShelves_selenium.py
功能：读取本地 Excel，登录抖店后台，依次完成「平台标品→发布商品」流程。
"""
import json
import os
import sys
curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)
import time
import pandas as pd
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException

# 以下三个包需要你自己实现，保持与原项目一致
from common.utils import base
from common.service import service
from common.utils.driver import sincerely_detection, Driver
# from common.utils import crypto
# 为了 demo，这里 mock 掉


class DyShelvesSelenium:
    def __init__(self):
        self.browser = sincerely_detection()
        self.driver = Driver(self.browser)
        self.wait = WebDriverWait(self.browser, 10)
        self.error_message = ""
        self.excel_file = os.path.join(os.getcwd(), "data", "douyin.xlsx")

    # region 通用等待/点击封装
    def wait_for_ele(self, locator: tuple, timeout=10):
        try:
            return self.wait.until(EC.presence_of_element_located(locator))
        except TimeoutException:
            return None

    def safe_click(self, locator: tuple, max_retry=3):
        """点击直到成功或达到重试次数"""
        for _ in range(max_retry):
            try:
                ele = self.wait.until(EC.element_to_be_clickable(locator))
                ele.click()
                return True
            except Exception as e:
                time.sleep(1)
                self.close_modal()
            raise e

    def close_modal(self):
        """统一关闭常见弹窗/引导层"""
        for xpath in [
            '//div[@class="auxo-modal-content"]//button[@class="auxo-modal-close"]',
            '//div[@class="ecom-guide-normal-actions"]//button',
            '//div[contains(@class,"index_bg")]//div[contains(@class,"index_union")]'
        ]:
            try:
                self.browser.find_element(By.XPATH, xpath).click()
            except NoSuchElementException:
                continue
    # endregion

    # region 主流程
    def start(self):
        dfs = base.readFiles(self.excel_file)
        if "结果" not in dfs.columns:
            dfs["结果"] = ""
        self.browser.get('https://fxg.jinritemai.com/ffa/mshop/homepage/index')
        if not self.driver.wait_for_element('//div[@id="homepage-sub-app-provider"]',120):
            print("请先登录抖音后台")
            return
        # 进入平台标品页面  
        self.browser.get(
            "https://fxg.jinritemai.com/ffa/g/spu-record?type=create&btm_ppre=a0.b0.c0.d0&btm_pre=a0.b0.c0.d0"
        )
        wait_time = 30  # 等待时间，单位秒
        while '4000' not in self.browser.find_element(By.XPATH, '//body').get_attribute('style'):
            time.sleep(1)
            wait_time -= 1
            if wait_time <= 0:
                break
        self.browser.execute_script('document.querySelector("body").style= ""')
        self.driver.wait_for_element('//div[@id="rc-tabs-0-tab-platform"]')
        time.sleep(1)
        self.driver.safe_click('//div[@id="rc-tabs-0-tab-platform"]')
        time.sleep(1)
        self.driver.safe_click('//div[@data-btm="c74711" and @style="display: block;"]//div[.="处理状态"]/parent::*//div[@class="ecom-g-select-selector"]')
        time.sleep(1)
        self.driver.safe_click('//div[@class="rc-virtual-list"]//div[@label="已上线"]')
        time.sleep(0.5)
        for idx, df in dfs.iterrows():
            if pd.notna(df['结果']) and str(df['结果']) not in ('', 'nan'):
                continue

            packing = str(df["规格"]) if "规格" in dfs.columns and pd.notna(df["规格"]) else ""
            
            if self.process_single_product(str(df["SPU"]), str(df["产品ID"]), str(df["价格"]), packing):
                dfs.at[idx, "结果"] = "商品提交成功"
                print(f"商品 {df['产品ID']} 上传成功")
                
            else:
                message = '未知错误'
                if self.error_message:
                    message = self.error_message
                else:
                    try:
                        message = self.browser.find_element(By.XPATH, '//div[contains(@class,"style_errorInfo")]').text
                    except NoSuchElementException:
                        pass
                dfs.at[idx, "结果"] = f"商品提交失败,{message}"
            if len(self.browser.window_handles) > 1:
                self.browser.close()
                self.browser.switch_to.window(self.browser.window_handles[0])
            base.writeFiles(self.excel_file, dfs)


    def process_single_product(self, spu, product_id, price, packing):
        try:
            self.error_message=""
            # self.browser.refresh()  # 防止页面残留状态
            self.driver.wait_for_element('//div[@data-btm="c74711" and @style="display: block;"]//span[@class="ecom-g-sp-input"]/input')
            time.sleep(0.5)
            self.driver.find_element('//div[@data-btm="c74711" and @style="display: block;"]//span[@class="ecom-g-sp-input"]/input').send_keys(Keys.CONTROL + 'a')  # 全选输入框内容
            time.sleep(0.5)
            self.driver.find_element('//div[@data-btm="c74711" and @style="display: block;"]//span[@class="ecom-g-sp-input"]/input').send_keys(spu)
            time.sleep(0.5)
            self.driver.safe_click('//div[@data-btm="c74711" and @style="display: block;"]//button[.="查询"]')

            product = service.getProduct(product_id)
            images = product["images"]
            handbook = product["product"]

            common_title = handbook["commonTitle"]
            brand_name = handbook["brandName"]
            packing = packing if packing else handbook["packing"]
            approval_number = handbook["approvalNumber"].split("(")[0]
            title = brand_name + common_title + packing
            if not self.driver.wait_for_element(f'//div[@data-btm="c74711" and @style="display: block;"]//tbody[@class="ecom-g-table-tbody"]//td[contains(.,"{spu}")]', 10):
                self.error_message = "未找到上线标品"
                return False


            # time.sleep(4)
            # # 等待表格加载
            # WebDriverWait(self.browser, 10).until(EC.any_of(
            #     EC.visibility_of_element_located((By.XPATH, f'//div[@data-btm="c74711" and @style="display: block;"]//tbody[@class="ecom-g-table-tbody"]//td[contains(.,"{spu}")]')),
            #     EC.visibility_of_element_located((By.XPATH, f'//div[@data-btm="c74711" and @style="display: block;"]//tbody[@class="ecom-g-table-tbody"]//td[contains(.,"暂无数据")]')),
            # ))
            # time.sleep(2)
            # # 检查是否有数据
            # if self.driver.doesWebElementExist('//div[@data-btm="c74711" and @style="display: block;"]//tbody[@class="ecom-g-table-tbody"]//td[contains(.,"暂无数据")]'):
            #     self.error_message = "未找到上线标品"
            #     return False
            
            eles = self.browser.find_elements(By.XPATH, f'//div[@data-btm="c74711" and @style="display: block;"]//tbody[@class="ecom-g-table-tbody"]//td[contains(.,"{spu}")]')
            if len(eles)>1:
                self.error_message = "条码对应多个标品"
                return False
            # 发布商品
            self.driver.safe_click(('//div[@data-btm="c74711" and @style="display: block;"]//tbody[@class="ecom-g-table-tbody"]/tr[1]//span[.="发布商品"]/a'))

            # 切换到新窗口
            self.wait.until(lambda d: len(d.window_handles) > 1)
            self.browser.switch_to.window(self.browser.window_handles[-1])
            self.driver.wait_for_element("//body")
            item_images = base.getItemImages(images)
            if not self.detail(product_id, item_images, price):
                return False

            # 等待成功提示
            # if result == "":
            #     try:
            #         WebDriverWait(self.driver, 10).until(
            #             EC.presence_of_element_located((By.XPATH, '//div[contains(.,"商品提交成功")]'))
            #         )
            #     except TimeoutException:
            #         result = "上传失败,其余情况"
            return True
        except Exception as e:
            self.error_message = str(e)
            print("处理商品时出错：", e)
            return False
    # endregion

    # region 商品详情页填写
    def detail(self, product_id, item_imgs, price):
        # if len(item_imgs) < 3:
        #     self.error_message = "图片数量不足3个"
        #     return False
        self.browser.execute_script("window.onbeforeunload = null;")

        # 商品标题
        brand = self.driver.find_element('//div[@attr-field-id="类目属性"]//div[@attr-field-id="品牌"]//span[@class="ecom-g-select-selection-item"]').text
        common_title = self.driver.find_element('//div[@attr-field-id="类目属性"]//div[@attr-field-id="药品通用名"]//input').get_attribute('value')
        packing = self.driver.find_element('//div[@attr-field-id="类目属性"]//div[@attr-field-id="规格"]//input').get_attribute('value')
        title = brand + common_title + packing
        self.driver.wait_for_element('//div[@attr-field-id="商品标题"]//input').send_keys(title)
        time.sleep(1)
        # 主图
        if not self.upload_imgs(product_id, item_imgs):
            return False
        time.sleep(1)
        if not self.price_item(product_id, price, 0):
            return False
        time.sleep(1)
        if not self.delivery():
            return False
        time.sleep(1)
        self.driver.safe_click('//div[contains(@class,"styles_footerBtn")]//button[.="发布商品"]')
        time.sleep(2)
        if not self.driver.wait_for_element('//div[contains(@class,"style_title") and contains(.,"商品提交成功")]', 30):
            return False
        # if self.browser.find_elements(By.XPATH, '//div[contains(@class,"index_publishErrorTextBottom")]'):
        #     self.error_message = "上传失败,标品部分必填属性缺失"
        #     return False
        return True

    def upload_imgs(self, product_id, item_imgs):
        eles = self.browser.find_elements(By.XPATH, '//div[@attr-field-id="主图"]//ul/div[@role="button"]')
        if len(eles) < 3:
        # 上传新主图，最多 5 张
            for idx, img_url in enumerate(item_imgs[:5], 1):
                location_image = base.downloadImgByUrl(img_url,f'{product_id}_{idx}.jpg')
                upload_input = self.browser.find_element(By.XPATH, '//div[@attr-field-id="主图"]//div[contains(@class,"material-upload-button")][1]//input')

                upload_input.send_keys(location_image)
                time.sleep(1)

                WebDriverWait(self.browser, 10).until(
                    lambda d: len(d.find_elements(By.XPATH, '//div[@attr-field-id="主图"]//picture')) == idx
                )
            time.sleep(1)
        # 商品详情图
        self.driver.safe_click('//div[@attr-field-id="商品详情"]//a[.="从主图填入"]')
        return True

    def price_item(self, product_id, price, stock):
        move_ele = self.browser.find_element(By.XPATH, '//div[@id="goodsEditScrollContainer-价格库存"]')
        self.browser.execute_script('arguments[0].scrollIntoView({block: "center", behavior: "smooth", inline: "center"});',move_ele)
        self.driver.find_element('//div[@attr-field-id="价格与库存"]//td[contains(@class,"attr-column-field_price")]//input').send_keys(price)
        self.driver.find_element('//div[@attr-field-id="价格与库存"]//td[contains(@class,"attr-column-field_code")]//input').send_keys(product_id)
        self.driver.find_element('//div[@attr-field-id="价格与库存"]//td[contains(@class,"attr-column-field_stock_info")]//input').send_keys(stock)

        return True
    def delivery(self):
        # self.browser.execute_script('window.scrollBy(0,300);')
        move_ele = self.browser.find_element(By.XPATH, '//div[@attr-field-id="商品状态"]')
        self.browser.execute_script('arguments[0].scrollIntoView({block: "center", behavior: "smooth", inline: "center"});',move_ele)
        time.sleep(0.5)
        self.driver.safe_click( '//div[@attr-field-id="运费模板"]//div[@class="ecom-g-select-selector"]')
        self.driver.safe_click('//div[@title="满19元包邮"]')
        
        delivery_policy = self.browser.find_element(By.XPATH, '//div[@attr-field-id="售后政策"]//div[@class="ecom-g-select-selector"]').text
        if delivery_policy != "不支持7天无理由退货":
            self.driver.safe_click('//div[@attr-field-id="售后政策"]//div[@class="ecom-g-select-selector"]')
            time.sleep(1)  # 等待下拉框出现，否则会找不到
            self.driver.safe_click('//div[@title="不支持7天无理由退货"]')
        # 商品状态
        # move_ele = self.browser.find_element(By.XPATH, '//div[@id="goodsEditScrollContainer-其他信息"]')
        # self.browser.execute_script('arguments[0].scrollIntoView({block: "center", behavior: "smooth", inline: "center"});',move_ele)
        # self.driver.safe_click( '//div[@attr-field-id="商品状态"]//input[@value=1]/parent::*')
        return True
    # endregion



if __name__ == "__main__":
    print("开始执行")
    bot = DyShelvesSelenium()
    bot.start()
    bot.browser.quit()
    # try:
    #     bot = DyShelvesSelenium()
    #     bot.start()
    # except Exception as e:
    #     print(f"发生错误: {e}")
    # finally:
    #     print("关闭浏览器")
    #     bot.browser.quit()
    print("执行完毕")