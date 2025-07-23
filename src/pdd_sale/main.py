# -*- coding: utf-8 -*-
import sys
import os
curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)
import time
import pandas as pd
import requests
import json
from selenium.webdriver import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.keys import Keys
from selenium.common.exceptions import TimeoutException, NoSuchElementException
from common.utils.driver import sincerely_detection, Driver
from common.utils import base
from common.service.service import getProduct
import base64
import pyautogui
import pyperclip
from datetime import datetime

class PDD_Sale:
    def __init__(self):
        self.browser = sincerely_detection()
        self.driver = Driver(self.browser)
        self.excel = os.path.join(os.getcwd(), 'data', 'pdd.xlsx')
        self.firstimage = ''
        self.max_spec_num = 1
        self.run_type = 'prod'  # 'prod' 或 'test'
        
    def wait_for_element(self, xpath, timeout=10):
        """等待元素出现"""
        try:
            element = WebDriverWait(self.browser, timeout).until(
                EC.presence_of_element_located((By.XPATH, xpath))
            )
            return element
        except TimeoutException:
            return None
    
    def wait_for_clickable(self, xpath, timeout=10):
        """等待元素可点击"""
        try:
            element = WebDriverWait(self.browser, timeout).until(
                EC.element_to_be_clickable((By.XPATH, xpath))
            )
            return element
        except TimeoutException:
            return None
    
    def safe_click(self, xpath, timeout=10):
        """安全点击元素"""
        element = self.wait_for_clickable(xpath, timeout)
        if element:
            self.browser.execute_script("arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});", element)
            try:
                element.click()
                return True
            except Exception:
                # 如果普通点击失败，尝试JS点击
                self.browser.execute_script("arguments[0].click();", element)
                return True
        return False
    
    def safe_type(self, xpath, text, clear=True, timeout=10):
        """安全输入文本"""
        element = self.wait_for_element(xpath, timeout)
        if element:
            self.browser.execute_script("arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});", element)
            if clear:
                element.clear()
            element.send_keys(text)
            return True
        return False
    
    def get_product_images(self, product_id):
        """获取商品图片"""
        try:
            data = requests.get(f'http://app-gateway-v3.internal.jianke.com/details/api/app/mainData/{product_id}')
            content = data.content.decode('utf-8')
            json_data = json.loads(content)
            images = json_data['images']
            use_images = list(filter(lambda image: 
                ('isAppDisplay' not in image or image['isAppDisplay'] != 1) and 
                ('imageUsage' not in image or image['imageUsage'] not in [3, 4, 5]), images))
            return list(map(lambda image: 
                image['imageUrl'] if 'http' in image['imageUrl'] 
                else f'https://img.tianditao.com{image["imageUrl"]}?x-oss-process=style/img800', 
                use_images))
        except Exception as e:
            print(f"获取商品图片失败: {e}")
            return []
    
    def upload_images(self, product_id):
        self.firstimage = ''
        """上传轮播图"""
        print("上传商品轮播图...")
        
        # 等待上传区域出现
        if not self.wait_for_element('//div[@class="goods-basic-container"]//div[@class="goods-basic-line carouse"]//div[@class="uploadImgEnter"]'):
            print("上传区域未找到")
            return False
        
        # 获取商品图片
        productData = getProduct(product_id)
        images = base.getItemImages(productData['images'])
        if not images:
            print("未获取到商品图片")
            return False
        
        # 限制只能上传10张图片
        if len(images) > 10:
            images = images[:10]
        
        # 上传图片
        for i, image in enumerate(images):
            print(f"上传第{i+1}张图片...")
            location_url = base.downloadImgByUrl(image)
            self.browser.find_element(By.XPATH,'//input[@data-tracking-click-viewid="carousel_img_localfile_upload"]').send_keys(location_url)
            time.sleep(1)
            wait_time = 10  # 等待时间
            while True:  # 等待上传完成
                if self.driver.doesWebElementExist(f'//div[@id="picture"]//div[contains(@class, "MaterialModalButton_v2_materialContainer")]/*[{i+1}]/div[@data-testid="beast-core-progress"]'):
                    time.sleep(1)  # 等待进度条消失
                    wait_time= wait_time - 1
                    if wait_time <= 0:
                        print(f"第{i+1}张图片上传超时")
                        break
                else:
                    if self.firstimage == '':
                        self.firstimage = location_url
                    break
        
        return True
    
    def handle_rx_category(self, df):
        """处理处方药分类"""
        print("处理处方药分类...")
        
        product_id, title, pizhun_num, brand, drug_name, tongyongming = \
            df['产品ID'], df['标题后缀'], df['批准文号'], df['品牌'], df['药品名称'], df['药品通用名']
        drug_specs = df['药品规格']
        biaopin = pizhun_num
        
        # 点击搜索框
        if not self.safe_click('//div[@class="standard-title"]/./following-sibling::div//input'):
            return False
        
        time.sleep(1)
        
        # 输入商品信息
        if not self.safe_type('//div[@class="standard-title"]/./following-sibling::div//input', biaopin):
            return False
        
        # 构建匹配的XPath
        xpath = f'//div[@data-testid="beast-core-portal-main"]//ul//li[contains(.,"{brand}") and contains(.,"{tongyongming}") and contains(.,"{drug_specs}")]'
        
        # 等待并点击匹配项
        if not self.safe_click(xpath):
            print("未找到匹配的标品")
            return False
        
        time.sleep(1)
        
        # 点击发布按钮
        if not self.safe_click('//button[@data-e2e-id="e2e-publish-button"]'):
            return False
        self.wait_for_element('//div[@id="goods-basic"]')
        time.sleep(2)
        
        # 上传图片
        if not self.upload_images(product_id):
            return False
        
        time.sleep(2)
        
        # 输入商品标题
        if not self.safe_type('//div[@class="title-label"]//input', title):
            return False
        self.fill_rx_basic_info(df)
        return True
    def fill_rx_basic_info(self, df):
        """填写处方药基本信息"""
        print("填写处方药基本信息...")
        shelf_life,expiry_date  = df['剩余保质期'], df['到期日期']
        # 剩余保质期
        if self.driver.doesWebElementExist('//label[contains(.,"剩余保质期")]/../../following-sibling::div//input'):
            shelf_life_input = self.driver.find_element('//label[contains(.,"剩余保质期")]/../../following-sibling::div//input')
            if not shelf_life_input.get_attribute('value'):
                self.safe_click('//label[contains(.,"剩余保质期")]/../../following-sibling::div//input')
                time.sleep(1)
                self.safe_click('//ul[@role="listbox"]//li[@role="option" and .="{}"]'.format(shelf_life))
                time.sleep(1)

        # 到期日期
        if self.driver.doesWebElementExist('//label[contains(.,"到期日期")]/../../following-sibling::div//input'):
            expiry_date_input = self.driver.find_element('//label[contains(.,"到期日期")]/../../following-sibling::div//input')
            if not expiry_date_input.get_attribute('value'):
                self.safe_click('//label[contains(.,"到期日期")]/../../following-sibling::div//input')
                self.select_simple_date(expiry_date)
                time.sleep(1)

    def handle_otc_category(self, df):
        """处理OTC药品分类"""
        print("处理OTC药品分类...")
        
        product_id, title, pizhun_num, brand, drug_name, drug_common_name = \
            df['产品ID'], df['标题后缀'], df['批准文号'], df['品牌'], df['药品名称'], df['药品通用名']
        drug_specs = df['药品规格']
        shelf_life,expiry_date  = df['剩余保质期'], df['到期日期']
        
        # 获取搜索框提示语
        search_placeholder = self.browser.find_element(By.XPATH, '//div[@class="category-search-standard-v2"]//div[@data-testid="beast-core-input"]//input').get_attribute('placeholder')
        
        # 点击搜索框
        if not self.safe_click('//div[@class="category-search-standard-v2"]//div[@data-testid="beast-core-input"]//input'):
            return False
        
        # 根据提示语决定搜索内容
        if "批准文号" in search_placeholder:
            search_text = pizhun_num
        else:
            search_text = f"{brand} {drug_common_name}"
        
        if not self.safe_type('//div[@class="category-search-standard-v2"]//div[@data-testid="beast-core-input"]//input', search_text):
            return False
        
        time.sleep(1)
        
        # 检查搜索结果
        try:
            first_result = self.browser.find_element(By.XPATH, '//div[@data-testid="beast-core-input-autoComplete-dropdown"]//div[@data-testid="beast-core-portal-main"]//li[1]').text
            if first_result == "暂无匹配标品":
                self.safe_click('//div[@class="category-search-standard-v2"]//div[@data-testid="beast-core-input"]//input/../div')
            else:
                # 选择匹配项
                if "批准文号" in search_placeholder:
                    xpath = f'//div[@data-testid="beast-core-input-autoComplete-dropdown"]//div[@data-testid="beast-core-portal-main"]//li[contains(.,"{pizhun_num}")]'
                else:
                    xpath = f'//div[@data-testid="beast-core-input-autoComplete-dropdown"]//div[@data-testid="beast-core-portal-main"]//li[contains(.,"{brand}") and contains(.,"{drug_common_name}") and contains(.,"{drug_specs}") and contains(.,"{pizhun_num}")]'
                
                if not self.safe_click(xpath):
                    self.safe_click('//div[@class="category-search-standard-v2"]//div[@data-testid="beast-core-input"]//input/../div')
        except Exception as e:
            print(f"处理搜索结果时出错: {e}")
            return False
        
        time.sleep(1)
        
        # 点击发布按钮
        if not self.safe_click('//button[@data-e2e-id="e2e-publish-button"]'):
            return False
        
        time.sleep(2)
        
        # 等待页面跳转
        wait_count = 0
        while 'https://mms.pinduoduo.com/goods/category' in self.browser.current_url:
            wait_count += 1
            if wait_count > 10:
                print("页面跳转超时")
                return False
            time.sleep(1)
        self.wait_for_element('//div[@id="goods-basic"]')
        time.sleep(1)
        # 上传图片
        if not self.upload_images(product_id):
            return False
        
        time.sleep(1)
        
        # 填写商品信息
        self.fill_otc_basic_info(title, drug_name, shelf_life, expiry_date)
        
        return True
    
    def fill_otc_basic_info(self, title, drug_name ,shelf_life, expiry_date):
        """填写OTC基本信息"""
        print("填写商品基本信息...")
        
        # 商品标题
        self.safe_type('//div[@class="goods-basic-line title"]//div[@class="title-label"]//input', title)
        
        # 商品属性
        property_fields = [
            ('药品名称', drug_name, False),
        ]
        
        for field_name, field_value, is_dropdown in property_fields:
            xpath = f'//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"{field_name}")]/../../following-sibling::div//input'
            if self.driver.doesWebElementExist(xpath):
                input_element = self.browser.find_element(By.XPATH, xpath)
                current_value = input_element.get_attribute('value')
                if not current_value:
                    if is_dropdown:
                        input_element.click()
                        time.sleep(1)
                    input_element.send_keys(field_value)
                    time.sleep(1)
                    if is_dropdown:
                        self.safe_click('//ul[@role="listbox"]//li[@role="option"][1]')
                        time.sleep(1)
        
        # 剩余保质期
        if self.driver.doesWebElementExist('//label[contains(.,"剩余保质期")]/../../following-sibling::div//input'):
            shelf_life_input = self.driver.find_element('//label[contains(.,"剩余保质期")]/../../following-sibling::div//input')
            if not shelf_life_input.get_attribute('value'):
                self.safe_click('//label[contains(.,"剩余保质期")]/../../following-sibling::div//input')
                time.sleep(1)
                self.safe_click('//ul[@role="listbox"]//li[@role="option" and .="{}"]'.format(shelf_life))
                time.sleep(1)

        # 到期日期
        if self.driver.doesWebElementExist('//label[contains(.,"到期日期")]/../../following-sibling::div//input'):
            expiry_date_input = self.driver.find_element('//label[contains(.,"到期日期")]/../../following-sibling::div//input')
            if not expiry_date_input.get_attribute('value'):
                self.safe_click('//label[contains(.,"到期日期")]/../../following-sibling::div//input')
                self.select_simple_date(expiry_date)
                time.sleep(1)

    def select_simple_date(self, date_string):
        """选择简单日期"""
        print("选择简单日期...")
        target_date = datetime.strptime(date_string, "%Y-%m-%d")
        target_year = target_date.year
        target_month = target_date.month
        target_day = target_date.day
        wait = WebDriverWait(self.browser, 10)
        self.wait_for_element('//div[@data-testid="beast-core-datePicker-dropdown-contentRoot"]')
        try:
            # 1. 等待日期选择器出现
            wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "[data-testid='beast-core-datePicker-dropdown-contentRoot']")))
            
            # 2. 导航到正确的年月
            self._navigate_to_target_year_month(target_year, target_month)
            
            # 3. 点击目标日期
            day_cell = wait.until(
                EC.element_to_be_clickable((By.XPATH, f"//div[@title='{target_day}' and not(contains(@class, 'RPR_disabled_5-161-0'))]"))
            )
            day_cell.click()
            
            print(f"成功选择日期: {target_year}-{target_month:02d}-{target_day:02d}")
            
        except Exception as e:
            print(f"选择日期失败: {e}")
    def _navigate_to_target_year_month(self, target_year, target_month):
        """
        导航到目标年月
        :param driver: WebDriver实例
        :param target_year: 目标年份
        :param target_month: 目标月份
        """
        try:
            # 获取当前显示的年份
            year_input = self.browser.find_element(By.XPATH, '//div[@data-testid="beast-core-datePicker-dropdown-contentRoot"]//input[@data-testid="beast-core-select-htmlInput"]')
            current_year_text = year_input.get_attribute("value")
            current_year = int(current_year_text.replace('年', ''))
            
            # 获取当前显示的月份
            month_element = self.browser.find_element(By.XPATH, '//div[@data-testid="beast-core-datePicker-dropdown-contentRoot"]//div[contains(@class,"RPR_headerSelector")]/span')
            current_month_text = month_element.text
            current_month = int(current_month_text.replace('月', ''))
            
            print(f"当前显示: {current_year}年{current_month}月")
            print(f"目标日期: {target_year}年{target_month}月")
            
            # 计算需要导航的月份差
            current_total_months = current_year * 12 + current_month
            target_total_months = target_year * 12 + target_month
            months_diff = target_total_months - current_total_months
            
            print(f"需要导航月份差: {months_diff}")
            
            # 根据月份差决定点击方向和次数
            if months_diff > 0:
                # 需要向前导航（点击右箭头）
                arrow_button = self.browser.find_element(By.CSS_SELECTOR, "[data-testid='beast-core-icon-right']")
                direction = "forward"
                clicks_needed = months_diff
            elif months_diff < 0:
                # 需要向后导航（点击左箭头）
                arrow_button = self.browser.find_element(By.CSS_SELECTOR, "[data-testid='beast-core-icon-left']")
                direction = "backward"
                clicks_needed = abs(months_diff)
            else:
                # 已经在目标年月，无需导航
                print("已经在目标年月，无需导航")
                return
            
            print(f"需要点击{direction}箭头 {clicks_needed} 次")
            
            # 执行导航点击
            for i in range(clicks_needed):
                arrow_button.click()
                time.sleep(0.3)  # 等待页面更新
                
                # 验证当前月份是否正确更新（可选的验证步骤）
                if i % 5 == 0:  # 每5次点击验证一次，避免过度验证
                    try:
                        updated_year_input = self.browser.find_element(By.XPATH, '//div[@data-testid="beast-core-datePicker-dropdown-contentRoot"]//input[@data-testid="beast-core-select-htmlInput"]')
                        updated_year = int(updated_year_input.get_attribute("value").replace('年', ''))
                        
                        updated_month_element = self.browser.find_element(By.XPATH, '//div[@data-testid="beast-core-datePicker-dropdown-contentRoot"]//div[contains(@class,"RPR_headerSelector")]/span')
                        updated_month = int(updated_month_element.text.replace('月', ''))
                        
                        print(f"导航进度: {i+1}/{clicks_needed}, 当前: {updated_year}年{updated_month}月")
                    except:
                        pass  # 如果验证失败，继续导航
            
            # 最终验证是否到达目标年月
            final_year_input = self.browser.find_element(By.XPATH, '//div[@data-testid="beast-core-datePicker-dropdown-contentRoot"]//input[@data-testid="beast-core-select-htmlInput"]')
            final_year = int(final_year_input.get_attribute("value").replace('年', ''))
            
            final_month_element = self.browser.find_element(By.XPATH, '//div[@data-testid="beast-core-datePicker-dropdown-contentRoot"]//div[contains(@class,"RPR_headerSelector")]/span')
            final_month = int(final_month_element.text.replace('月', ''))
            
            if final_year == target_year and final_month == target_month:
                print(f"成功导航到目标年月: {target_year}年{target_month}月")
            else:
                print(f"导航失败，当前: {final_year}年{final_month}月，目标: {target_year}年{target_month}月")
                
        except Exception as e:
            print(f"导航年月时发生错误: {e}")
    def handle_specs_and_inventory(self, df):
        """处理规格与库存"""
        print("处理规格与库存...")
        spec_fields = ['规格名称', '库存', '拼单价', '单买价', '规格编码']
        first_catalog = df['一级分类']
        specs = []
        for spec_num in range(0, self.max_spec_num + 1):
            spec_data = {}
            has_data = False
            
            for field in spec_fields:
                if spec_num == 0:
                    # 第一个规格，列名带.1后缀
                    col_name = f"{field}"
                else:
                    # 其他规格，列名带相应数字后缀
                    col_name = f"{field}.{spec_num}"
                
                value = df[col_name]
                spec_data[field] = value
                if pd.notna(value) and value != '':
                    has_data = True
            # 只有当规格有数据时才添加
            if has_data:
                specs.append(spec_data)

        goods_spec = df['商品规格']
        product_id = df['产品ID']
        discount= df['满件折扣']
        if '处方' in first_catalog:
            # 处方药处理
            # num = "".join(filter(str.isdigit, goods_spec))
            # self.safe_type('//input[@placeholder= "自定义包装数量"]', num)
            for index, spec in enumerate(specs):
                guige = spec['规格名称']
                index = index + 1
                self.safe_type(f'//div[@class="package-container"]//div[contains(@class,"package-item-container")][{index}]//input[@placeholder= "自定义包装数量"]', guige)
                time.sleep(0.5)
                self.driver.element_blur()
                self.safe_click(f'//div[@class="package-container"]//div[contains(@class,"package-item-container")][{index}]//input[@data-testid="beast-core-select-htmlInput"]')
                time.sleep(0.5)
                if self.driver.doesWebElementExist(f'//ul[@role="listbox"]//li[@role="option" and contains(.,"{goods_spec}")]'):
                    self.safe_click(f'//ul[@role="listbox"]//li[@role="option" and contains(.,"{goods_spec}")]')
                else :
                    self.safe_click(f'//ul[@role="listbox"]//li[@role="option"][1]')
            time.sleep(0.5)
        else:
            # 添加规格类型
            if self.safe_click('//button[contains(.,"添加规格类型")]'):
                time.sleep(1)
                self.safe_click('//input[@placeholder= "规格类型1"]')
                time.sleep(1)
                self.safe_click(f'//div[contains(@class,"dropdownMain")]//ul/li[contains(.,"{goods_spec}")]')
                time.sleep(1)
                for index, spec in enumerate(specs):
                    guige = spec['规格名称']
                    index = index + 1
                    self.safe_type(f'//div[@class="goods-spec-row-box"]//div[@data-testid="beast-core-grid-col-wrapper"]/div/div[{index}]//input[@placeholder= "请输入规格名称"]', guige)
                    time.sleep(1)
                    self.driver.element_blur()
                    time.sleep(0.5)
                time.sleep(0.5)
        for index, spec in enumerate(specs):
            guige = spec['规格名称']
            storage = spec['库存']
            pindan_price = spec['拼单价']
            single_price = spec['单买价']
            guidecode = spec['规格编码']
            time.sleep(0.5)
            index = index + 1
            # 价格及库存
            price_fields = [
                (f'//div[@data-e2e-id="e2e-sku-table"]//tbody//tr[{index}]//td[contains(@class, "sku-input")][1]//input', storage),
                (f'//div[@data-e2e-id="e2e-sku-table"]//tbody//tr[{index}]//td[contains(@class, "sku-input")][2]//input', pindan_price),
                (f'//div[@data-e2e-id="e2e-sku-table"]//tbody//tr[{index}]//td[contains(@class, "sku-input")][3]//input', single_price),
                (f'//div[@data-e2e-id="e2e-sku-table"]//tbody//tr[{index}]//td[contains(@class, "sku-input")][4]//input', str(guidecode)),
            ]

            for xpath, value in price_fields:
                if self.driver.doesWebElementExist(xpath):
                    input_element = self.browser.find_element(By.XPATH, xpath)
                    input_element.clear()
                    input_element.send_keys(value)
                    time.sleep(1)

                # 设置预览图
            self.set_preview_image(index)
        time.sleep(1)
        self.safe_type('//div[@id="out_goods_sn"]//input', str(product_id))
        # 满减折扣
        self.driver.find_element('//input[@data-tracking-viewid="count_discount"]').send_keys(Keys.CONTROL+'a')
        self.driver.find_element('//input[@data-tracking-viewid="count_discount"]').send_keys(str(discount))
        time.sleep(1)
        
        return True
    
    def set_preview_image(self, index):
        """设置预览图"""
        print("设置预览图...")
        # self.browser.find_element(By.XPATH,f'//div[@data-e2e-id="e2e-sku-table"]//tbody//tr[{index}]//div[@class="goods-sku-img"]//input').send_keys(self.firstimage)
        if not self.safe_click(f'//div[@data-e2e-id="e2e-sku-table"]//tbody//tr[{index}]//div[@class="goods-sku-img"]//span[@class="sku-preview-img"]'):
            return False
        time.sleep(0.5)
        if not self.wait_for_element('//div[@data-testid="beast-core-modal-inner"]'):
            return False
        time.sleep(0.5)
        if not self.safe_click('//div[@data-testid="beast-core-modal-inner"]//button[contains(.,"本地上传")]'):
            return False
        time.sleep(1)
        self.safe_click('//div[@data-testid="beast-core-modal-inner"]//button[contains(.,"选择图片")]')
        time.sleep(1)
        pyperclip.copy(self.firstimage)
        pyautogui.hotkey('ctrl', 'v')
        time.sleep(1)
        pyautogui.press('enter')
        # pyautogui.write(self.firstimage)
        # pyautogui.press('enter')
        # time.sleep(1)
        
        # 复制图片链接并粘贴
        # self.browser.execute_script(f"navigator.clipboard.writeText('{self.firstimage}')")
        # time.sleep(0.5)
        
        # ActionChains(self.browser).key_down(Keys.CONTROL).send_keys('v').key_up(Keys.CONTROL).perform()
        # time.sleep(1)
        
        # ActionChains(self.browser).send_keys(Keys.ENTER).perform()
        
        # 等待图片上传完成
        wait_time = 10
        while wait_time > 0:
            if self.driver.doesWebElementExist('//div[@data-testid="beast-core-card"]//label[@data-checked="true"]'):
                break
            time.sleep(1)
            wait_time -= 1
        
        if wait_time <= 0:
            raise Exception("等待图片上传超时")
        
        time.sleep(1)
        
        # 确认选择
        self.safe_click('//button[contains(.,"确认")]')
        
        return True
    
    
    def server_verify(self, df):
        deliver = df['发货时长']
        if not self.safe_click(f'//div[@id="shipment_limit_second"]//label[contains(.,"{deliver}")]//div[@data-testid="beast-core-radio-radioIcon"]'):
            return False
        """服务器校验"""
        print("服务器校验...")
        return True

    def submit_product(self, df):
        """提交商品"""
        print("提交商品...")


        if self.run_type == "test":
            print("保存草稿...")
            if self.safe_click('//div[@class="goods-footer"]/button[contains(.,"保存草稿")]'):
                time.sleep(1)
                self.safe_click('//div[@data-testid="beast-core-modal-inner"]//button')
                time.sleep(2)
                return True
        else:
            print("提交并上架...")
            if self.safe_click('//div[@class="goods-footer"]/button[contains(.,"提交并上架")]'):
                time.sleep(1)
            
            if df['剩余保质期'] == '6个月以内':
                self.wait_for_element('//div[@data-testid="beast-core-modal-inner"]')
                time.sleep(1)
                self.safe_click('//div[@data-testid="beast-core-modal-inner"]//button[@data-testid="beast-core-modal-ok-button"]')
                time.sleep(1)
                # 等待提交完成
                submit_wait = 0
                while 'success' not in self.browser.current_url:
                    submit_wait += 1
                    if submit_wait > 20:
                        return False
                    time.sleep(1)
                
                return True
        
        return False
    
    def process_single_product(self, index, df):
        """处理单个商品"""
        try:
            product_id, common_name, first_catalog, second_catalog, third_catalog = \
                df['产品ID'], df['药品通用名'], df['一级分类'], df['二级分类'], df['三级分类']
            
            print(f"处理商品: {common_name}")
            
            # 跳转到商品分类页面
            self.browser.get('https://mms.pinduoduo.com/goods/category')
            time.sleep(1)
            
            # 等待分类容器加载
            if not self.wait_for_element('//div[@class="cate-container"]'):
                return False
            
            # 选择商品分类
            self.select_category(first_catalog, second_catalog, third_catalog)
            
            # 根据分类处理商品
            category_handlers = {
                'OTC': self.handle_otc_category,
                '处方': self.handle_rx_category,
                # '保健食品': self.handle_baojian_category,
                # '器械保健': self.handle_yiliaoqixie_category,
                # '成人用品': self.handle_audit_goods_category,
            }
            
            success = False
            for category_type, handler in category_handlers.items():
                if category_type in first_catalog:
                    success = handler(df)
                    break
            
            if not success:
                print(f"未找到对应的分类处理方法: {first_catalog}")
                return False
            
            # 处理规格与库存
            if not self.handle_specs_and_inventory(df):
                return False
            
            if not self.server_verify(df):
                return False
            # 提交商品
            if not self.submit_product(df):
                return False
            
            return True
            
        except Exception as e:
            print(f"处理商品时出错: {e}")
            return False
    
    def select_category(self, first_catalog, second_catalog, third_catalog):
        """选择商品分类"""
        print("选择商品分类...")
        
        # 一级分类
        self.safe_click(f'//div[@class="cate-container"]/div[1]//div[contains(@class, "all-items-container")]//li[contains(.,"{first_catalog}")]')
        time.sleep(1)
        
        if not '处方' in first_catalog:
        # 二级分类
            if str(second_catalog) != 'nan':
                self.safe_click(f'//div[@class="cate-container"]/div[2]//div[contains(@class, "all-items-container")]//li[contains(.,"{second_catalog}")]')
                time.sleep(1)
            
            # 三级分类
            if str(third_catalog) != 'nan':
                self.safe_click(f'//div[@class="cate-container"]/div[3]//div[contains(@class, "all-items-container")]//li[contains(.,"{third_catalog}")]')
                time.sleep(1)
    
    # def handle_baojian_category(self, df):
    #     """处理保健食品分类"""
    #     print("处理保健食品分类...")
    #     # 实现保健食品的具体处理逻辑
    #     return True
    
    # def handle_yiliaoqixie_category(self, df):
    #     """处理医疗器械分类"""
    #     print("处理医疗器械分类...")
    #     # 实现医疗器械的具体处理逻辑
    #     return True
    
    # def handle_audit_goods_category(self, df):
    #     """处理成人用品分类"""
    #     print("处理成人用品分类...")
    #     # 实现成人用品的具体处理逻辑
    #     return True
    
    def start(self):
        """开始自动上架流程"""
        print("开始商品自动上架...")
        
        # 读取Excel文件
        dfs = pd.read_excel(self.excel, dtype=str, header=0)
        
        # 添加结果列
        if '结果' not in dfs.columns:
            dfs['结果'] = ''
        
        for col in dfs.columns:
            if '.' in col:
                parts = col.split('.')
                if len(parts) == 2 and parts[1].isdigit():
                    self.max_spec_num = max(self.max_spec_num, int(parts[1]))

        # 跳转到拼多多后台
        self.browser.get('https://mms.pinduoduo.com/home')
        
        # 等待登录
        if not self.wait_for_element('//div[@id="__next"]', 120):
            print("请先登录拼多多后台")
            return
        
        # 处理每个商品
        for index, df in dfs.iterrows():
            try:
                # 跳过已上传的商品
                if pd.notna(df['结果']) and str(df['结果']) not in ('', 'nan'):
                    continue
                
                # 处理单个商品
                if self.process_single_product(index, df):
                    dfs.at[index, '结果'] = '上传成功'
                    print(f"商品 {df['药品通用名']} 上传成功")
                else:
                    message = '商品信息不匹配'
                    if self.driver.doesWebElementExist('//div[@class="error-message-content"]'):
                        message = self.driver.find_element('//div[@class="error-message-content"]').text
                    dfs.at[index, '结果'] = f'上传失败,{message}'
                    print(f"商品 {df['药品通用名']} 上传失败")
                
                # 保存结果
                dfs.to_excel(self.excel, index=False)
                
            except Exception as e:
                print(f"处理商品时出错: {e}")
                dfs.at[index, '结果'] = f'上传失败,系统错误: {str(e)}'
                dfs.to_excel(self.excel, index=False)
    
    def __del__(self):
        """析构函数"""
        if hasattr(self, 'browser'):
            self.browser.quit()


if __name__ == '__main__':
    pdd_automation = PDD_Sale()
    pdd_automation.start()
    # try:
    #     pdd_automation.start()
    # except Exception as e:
    #     print(f"自动化流程出错: {e}")
    # finally:
    #     pdd_automation.browser.quit()