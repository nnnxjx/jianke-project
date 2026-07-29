# -*- coding: utf-8 -*-
"""
测试归一化API的匹配功能
参考pdd_sale流程，打开分类页面到输入国药准字阶段，调用归一化接口进行匹配测试
"""
import sys
import os

curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)

import time
import pandas as pd
import random
import requests
import json
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from common.utils.driver import Driver, undriver_detection
from common.utils import base


class NormalizeAPITester:
    """归一化API测试类"""

    def __init__(self, browser):
        self.browser = browser
        self.driver = Driver(self.browser)
        self.excel = os.path.join(os.getcwd(), "data", "pdd.xlsx")
        self.normalize_api_url = "http://172.17.240.85:8005/api/normalize"
        self.test_results = []

    def call_normalize_api(self, text):
        """调用归一化接口"""
        try:
            response = requests.post(
                self.normalize_api_url,
                headers={'Content-Type': 'application/json'},
                json={'text': text},
                timeout=10
            )
            result = response.json()
            print(f"归一化接口返回: {json.dumps(result, ensure_ascii=False, indent=2)}")
            return result
        except Exception as e:
            print(f"归一化接口调用失败: {e}")
            return None

    def wait_for_element(self, xpath, timeout=10):
        """等待元素出现"""
        try:
            element = WebDriverWait(self.browser, timeout).until(
                EC.presence_of_element_located((By.XPATH, xpath))
            )
            return element
        except:
            return None

    def safe_click(self, xpath, timeout=10):
        """安全点击元素"""
        try:
            element = WebDriverWait(self.browser, timeout).until(
                EC.element_to_be_clickable((By.XPATH, xpath))
            )
            self.browser.execute_script(
                "arguments[0].scrollIntoView({block: 'center',behavior: 'smooth', inline: 'center'});",
                element
            )
            time.sleep(0.5)
            element.click()
            time.sleep(random.uniform(1, 2))
            return True
        except:
            return False

    def safe_type(self, xpath, text, clear=True, timeout=10):
        """安全输入文本"""
        try:
            element = self.wait_for_element(xpath, timeout)
            if element:
                self.browser.execute_script(
                    "arguments[0].scrollIntoView({block: 'center',behavior: 'smooth', inline: 'center'});",
                    element
                )
                if clear:
                    element.clear()
                element.send_keys(text)
                time.sleep(random.uniform(1, 2))
                return True
        except:
            pass
        return False

    def get_page_candidates(self):
        """获取页面上的候选标品列表"""
        candidates = []
        try:
            # 等待下拉列表出现
            time.sleep(2)
            elements = self.browser.find_elements(
                By.XPATH,
                '//div[@data-testid="beast-core-input-autoComplete-dropdown"]//ul//li[contains(@class,"searchItem")]'
            )

            for ele in elements:
                text = ele.text.strip()
                if text and "暂无匹配" not in text:
                    candidates.append({
                        'element': ele,
                        'text': text
                    })

            print(f"\n页面候选标品数量: {len(candidates)}")
            for i, candidate in enumerate(candidates):
                print(f"  [{i}] {candidate['text']}")

        except Exception as e:
            print(f"获取页面候选标品失败: {e}")

        return candidates

    def normalize_and_match_candidates(self, candidates, excel_data):
        """对每个候选标品调用归一化接口，并与Excel数据进行匹配"""
        print(f"\n步骤7: 对每个候选标品调用归一化接口进行匹配")
        print("-" * 80)

        # 先对Excel数据调用归一化接口，获取标准信息
        excel_full_text = f"{excel_data.get('品牌', '')} {excel_data.get('药品通用名', '')} {excel_data.get('药品规格', '')} {excel_data.get('批准文号', '')}"
        print(f"\n[Excel数据] 归一化输入: {excel_full_text}")
        excel_normalize = self.call_normalize_api(excel_full_text)

        if not excel_normalize or 'data' not in excel_normalize:
            print("Excel数据归一化失败")
            return None, []

        excel_data_normalized = excel_normalize['data']
        target_brand = excel_data_normalized.get('brand', '').strip()
        target_common_name = excel_data_normalized.get('common_name', '').strip()
        target_spec = excel_data_normalized.get('spec', '').strip()

        # 如果brand为空，尝试从trade_name的括号中提取
        if not target_brand:
            trade_name = excel_data_normalized.get('trade_name', '')
            target_brand = self.extract_brand_from_trade_name(trade_name)

        print(f"[Excel数据] 归一化结果:")
        print(f"  品牌: {target_brand}")
        print(f"  通用名: {target_common_name}")
        print(f"  规格: {target_spec}")

        # 对每个候选标品调用归一化接口
        matched_candidates = []
        all_candidate_results = []  # 保存所有候选品的详细信息

        for i, candidate in enumerate(candidates):
            print(f"\n{'='*60}")
            print(f"候选标品 [{i}]: {candidate['text']}")
            print(f"{'='*60}")

            # 调用归一化接口
            candidate_normalize = self.call_normalize_api(candidate['text'])

            candidate_result = {
                'index': i,
                'original_text': candidate['text'],
                'normalized_data': None,
                'brand_match': False,
                'common_name_match': False,
                'spec_match': False,
                'is_matched': False
            }

            if not candidate_normalize or 'data' not in candidate_normalize:
                print(f"  ✗ 归一化失败")
                candidate_result['error'] = '归一化失败'
                all_candidate_results.append(candidate_result)
                continue

            candidate_data = candidate_normalize['data']
            candidate_result['normalized_data'] = candidate_data

            candidate_brand = candidate_data.get('brand', '').strip()
            candidate_common_name = candidate_data.get('common_name', '').strip()
            candidate_spec = candidate_data.get('spec', '').strip()

            # 如果brand为空，尝试从trade_name的括号中提取
            if not candidate_brand:
                trade_name = candidate_data.get('trade_name', '')
                candidate_brand = self.extract_brand_from_trade_name(trade_name)

            print(f"  归一化结果:")
            print(f"    品牌: {candidate_brand}")
            print(f"    通用名: {candidate_common_name}")
            print(f"    规格: {candidate_spec}")

            # 比对：品牌、通用名、规格一致
            brand_match = self.is_match(target_brand, candidate_brand)
            common_name_match = self.is_match(target_common_name, candidate_common_name)
            spec_match = self.is_match(target_spec, candidate_spec)

            candidate_result['brand_match'] = brand_match
            candidate_result['common_name_match'] = common_name_match
            candidate_result['spec_match'] = spec_match

            print(f"\n  匹配结果:")
            print(f"    品牌匹配: {'✓' if brand_match else '✗'} ({target_brand} vs {candidate_brand})")
            print(f"    通用名匹配: {'✓' if common_name_match else '✗'} ({target_common_name} vs {candidate_common_name})")
            print(f"    规格匹配: {'✓' if spec_match else '✗'} ({target_spec} vs {candidate_spec})")

            if brand_match and common_name_match and spec_match:
                print(f"\n  ✓✓✓ 完全匹配！")
                candidate_result['is_matched'] = True
                matched_candidates.append({
                    'index': i,
                    'candidate': candidate,
                    'normalized': candidate_data,
                    'match_score': 3
                })
            else:
                match_count = sum([brand_match, common_name_match, spec_match])
                if match_count > 0:
                    print(f"\n  ⚠ 部分匹配 ({match_count}/3)")
                else:
                    print(f"\n  ✗ 不匹配")

            all_candidate_results.append(candidate_result)

        best_match = matched_candidates[0] if matched_candidates else None
        return best_match, all_candidate_results

    def extract_brand_from_trade_name(self, trade_name):
        """从trade_name的括号中提取品牌"""
        import re
        if not trade_name:
            return ''

        # 匹配括号内的内容
        match = re.search(r'[（(]([^)）]+)[)）]', trade_name)
        if match:
            brand = match.group(1).strip()
            print(f"    从trade_name提取品牌: {trade_name} -> {brand}")
            return brand
        return ''

    def is_match(self, text1, text2):
        """判断两个文本是否匹配"""
        if not text1 or not text2:
            return False

        text1 = text1.strip()
        text2 = text2.strip()

        # 完全相同
        if text1 == text2:
            return True

        # 包含关系
        if text1 in text2 or text2 in text1:
            return True

        return False

    def test_single_product(self, row_data):
        """测试单个产品"""
        print("\n" + "="*80)
        print(f"测试产品: {row_data.get('药品通用名', 'N/A')}")
        print("="*80)

        # 1. 打开拼多多分类页面
        print("\n步骤1: 打开拼多多分类页面")
        self.browser.get("https://mms.pinduoduo.com/goods/category?msfrom=mms_sidenav")

        # 等待页面加载完成
        page_loaded = False
        wait_xpaths = [
            '//div[@class="cate-container-v2"]',
            '//div[@class="cate-container"]',
            '//div[@id="__next"]'
        ]

        for xpath in wait_xpaths:
            if self.wait_for_element(xpath, 10):
                print(f"✓ 页面加载成功")
                page_loaded = True
                break

        if not page_loaded:
            print("✗ 页面加载失败")
            return False

        time.sleep(random.uniform(2, 3))

        # 2. 准备测试数据
        approval_no = row_data.get('批准文号', '')
        common_name = row_data.get('药品通用名', '')
        first_catalog = row_data.get('一级分类', '')

        if not approval_no or not common_name:
            print("✗ 批准文号或通用名为空，跳过")
            return False

        # 清理批准文号
        approval_no = approval_no.split("/")[0].split("(")[0].split("（")[0].strip()

        print(f"\n步骤2: 准备测试数据")
        print(f"  批准文号: {approval_no}")
        print(f"  品牌: {row_data.get('品牌', '')}")
        print(f"  通用名: {common_name}")
        print(f"  规格: {row_data.get('药品规格', '')}")
        print(f"  分类: {first_catalog}")

        # 3. 在关键词搜索框输入通用名搜索分类
        print(f"\n步骤3: 搜索分类")
        search_input_xpath = '//div[@class="keywords-search"]//input'

        if not self.safe_type(search_input_xpath, common_name):
            print("✗ 无法输入搜索关键词")
            return False

        print(f"✓ 已输入通用名: {common_name}")

        # 点击输入框以触发下拉列表
        time.sleep(1)
        if not self.safe_click(search_input_xpath):
            print("✗ 无法点击搜索框")
            return False

        print(f"✓ 已点击搜索框，等待下拉列表...")
        time.sleep(2)

        # 4. 等待下拉列表并选择分类
        print(f"\n步骤4: 选择分类")

        # 等待自动完成下拉列表出现
        dropdown_xpath = '//div[@data-testid="beast-core-input-autoComplete-dropdown"]'
        if not self.wait_for_element(dropdown_xpath, 5):
            print("✗ 分类下拉列表未出现")
            return False

        time.sleep(1)

        # 查找包含 OTC 或处方药的分类选项
        target_category = "OTC药品" if "OTC" in first_catalog else "处方药"
        category_xpath = f'//div[@data-testid="beast-core-input-autoComplete-dropdown"]//ul/li[contains(@class,"searchItem") and contains(.,"{target_category}")]'

        if not self.safe_click(category_xpath):
            print(f"✗ 未找到分类: {target_category}")
            return False

        print(f"✓ 已选择分类: {target_category}")

        # 等待表单展开
        time.sleep(3)

        # 5. 查找批准文号输入框（使用与pdd_sale相同的逻辑）
        print(f"\n步骤5: 查找批准文号输入框")

        # 使用与 pdd_sale 完全相同的 XPath 顺序
        approval_input_xpaths = [
            '//label[contains(.,"批准文号")]/../../following-sibling::div//input',
            '//label[contains(.,"批准文号")]/ancestor::*[@data-testid="beast-core-form-item"][1]//input[@data-testid="beast-core-input-htmlInput"]',
            '//div[contains(@class,"property-item")][.//label[contains(@class,"property-item-label") and contains(.,"批准文号")]]//input[@data-testid="beast-core-input-htmlInput"]',
        ]

        approval_input = None
        for xpath in approval_input_xpaths:
            # 使用 doesWebElementExist 检查（不等待）
            if self.driver.doesWebElementExist(xpath):
                approval_input = self.browser.find_element(By.XPATH, xpath)
                print(f"✓ 找到批准文号输入框")
                break

        if not approval_input:
            print("✗ 未找到批准文号输入框")
            print("可能原因: 表单未展开或页面结构变化")
            # 输出调试信息
            print("\n调试信息:")
            print(f"  当前URL: {self.browser.current_url}")
            # 检查是否有label
            if self.driver.doesWebElementExist('//label[contains(.,"批准")]'):
                print("  ✓ 页面上有'批准'相关的label")
            else:
                print("  ✗ 页面上没有'批准'相关的label")
            return False

        # 滚动到输入框
        self.browser.execute_script(
            "arguments[0].scrollIntoView({block: 'center', behavior: 'smooth', inline: 'center'});",
            approval_input
        )
        time.sleep(1)

        # 6. 输入批准文号并获取候选列表
        print(f"\n步骤6: 输入批准文号并获取候选列表")
        approval_input.click()
        time.sleep(0.5)
        approval_input.clear()
        approval_input.send_keys(approval_no)
        time.sleep(2)

        print(f"✓ 已输入批准文号: {approval_no}")

        # 获取候选标品列表
        candidates = self.get_page_candidates()

        if not candidates:
            print("✗ 未获取到候选标品")
            return False

        # 7. 对每个候选标品调用归一化接口并匹配
        matched, all_candidate_results = self.normalize_and_match_candidates(candidates, row_data)

        # 保存详细测试结果
        test_detail = {
            'product': row_data.get('药品通用名', ''),
            'approval_no': approval_no,
            'excel_data': {
                'brand': row_data.get('品牌', ''),
                'common_name': row_data.get('药品通用名', ''),
                'spec': row_data.get('药品规格', ''),
                'approval_no': approval_no,
            },
            'candidates': all_candidate_results,
            'matched': matched is not None,
            'matched_index': matched['index'] if matched else None,
        }

        if matched:
            print(f"\n" + "="*80)
            print(f"✓✓✓ 测试通过！找到匹配的标品")
            print(f"="*80)
            print(f"匹配的标品: {matched['candidate']['text']}")
            print(f"归一化数据: {json.dumps(matched['normalized'], ensure_ascii=False, indent=2)}")

            # 记录测试结果
            self.test_results.append({
                'product': row_data.get('药品通用名', ''),
                'approval_no': approval_no,
                'matched': True,
                'matched_text': matched['candidate']['text'],
                'normalized_data': matched['normalized'],
                'detail': test_detail
            })

            return True
        else:
            print(f"\n" + "="*80)
            print(f"✗✗✗ 测试失败！未找到匹配的标品")
            print(f"="*80)
            self.test_results.append({
                'product': row_data.get('药品通用名', ''),
                'approval_no': approval_no,
                'matched': False,
                'matched_text': '',
                'normalized_data': {},
                'detail': test_detail
            })
            return False

    def run_tests(self, limit=5):
        """运行测试"""
        print("开始归一化API测试...")

        # 读取Excel数据
        df = pd.read_excel(self.excel, dtype=str, header=0)
        print(f"读取到 {len(df)} 条数据")

        # 限制测试数量
        test_df = df.head(limit)

        for index, row in test_df.iterrows():
            try:
                self.test_single_product(row.to_dict())
                time.sleep(random.uniform(2, 3))
            except Exception as e:
                print(f"测试失败: {e}")
                import traceback
                traceback.print_exc()

        # 输出测试结果汇总
        print("\n" + "="*80)
        print("测试结果汇总")
        print("="*80)

        matched_count = sum(1 for r in self.test_results if r['matched'])
        total_count = len(self.test_results)

        print(f"总测试数: {total_count}")
        print(f"匹配成功: {matched_count}")
        print(f"匹配失败: {total_count - matched_count}")
        if total_count > 0:
            print(f"匹配率: {matched_count/total_count*100:.1f}%")

        print("\n详细结果:")
        for i, result in enumerate(self.test_results):
            status = "✓" if result['matched'] else "✗"
            print(f"{status} [{i+1}] {result['product']} - {result['approval_no']}")
            if result['matched']:
                print(f"    匹配: {result['matched_text']}")

        # 保存详细结果到JSON文件
        self.save_results_to_json()

    def save_results_to_json(self):
        """保存测试结果到JSON文件"""
        output_dir = os.path.join(os.getcwd(), "test_results")
        os.makedirs(output_dir, exist_ok=True)

        timestamp = time.strftime("%Y%m%d_%H%M%S")
        output_file = os.path.join(output_dir, f"normalize_test_{timestamp}.json")

        output_data = {
            'test_time': time.strftime("%Y-%m-%d %H:%M:%S"),
            'total_count': len(self.test_results),
            'matched_count': sum(1 for r in self.test_results if r['matched']),
            'match_rate': f"{sum(1 for r in self.test_results if r['matched'])/len(self.test_results)*100:.1f}%" if self.test_results else "0%",
            'results': []
        }

        for result in self.test_results:
            output_data['results'].append(result.get('detail', {}))

        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(output_data, f, ensure_ascii=False, indent=2)

        print(f"\n✓ 测试结果已保存到: {output_file}")


def main():
    """主函数"""
    print("="*80)
    print("归一化API测试工具")
    print("="*80)

    try:
        # 使用 undetected_chromedriver
        print("\n正在启动浏览器...")
        browser = undriver_detection()
        print("✓ 浏览器启动成功")
    except Exception as e:
        print(f"\n✗ 浏览器启动失败: {e}")
        print("\n请确保:")
        print("1. 已安装 Chromium (sincerely)")
        print("2. Python 版本为 3.11")
        input("\n按回车键退出...")
        return

    try:
        # 询问测试数量
        try:
            limit = int(input("\n请输入要测试的产品数量 (默认5): ") or "5")
        except:
            limit = 5

        print(f"\n将测试前 {limit} 个产品")
        input("按回车键开始测试...")

        tester = NormalizeAPITester(browser)
        tester.run_tests(limit=limit)

        print("\n测试完成！")
    except KeyboardInterrupt:
        print("\n\n测试被用户中断")
    except Exception as e:
        print(f"\n\n测试过程中出现错误: {e}")
        import traceback
        traceback.print_exc()
    finally:
        input("\n按回车键关闭浏览器...")
        try:
            browser.quit()
        except:
            pass


if __name__ == "__main__":
    main()
