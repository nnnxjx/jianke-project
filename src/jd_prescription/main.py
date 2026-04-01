import os
import sys
curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)
import time
import glob
import json
import zipfile
import shutil
import re
import requests
from requests.auth import HTTPBasicAuth
import pandas as pd
from decimal import Decimal, InvalidOperation
from datetime import datetime, timedelta
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
from common.utils.driver import detection, Driver
from common.service import service


if getattr(sys, 'frozen', False):
    base_path = sys._MEIPASS
    config_file_path = os.path.join(os.path.dirname(sys.executable), "config.json")
else:
    base_path = os.path.dirname(__file__)
    config_file_path = os.path.join(base_path, "config.json")

def read_config():
    try:
        with open(config_file_path, 'r', encoding='utf-8') as file:
            config = json.load(file)
            print("读取配置文件:", config)
            return config
    except Exception as e:
        print(f"读取配置文件失败: {e}")
        return None

def upload_image(file_path):
    with open(file_path, 'rb') as f:
        resp = requests.post(
            'http://service-gateway.internal.jianke.com/uploader/upload?module=prescriptionSign&name=oss2',
            files={'file': f},
            auth=HTTPBasicAuth('mall_app', 'JKapp.123'),
            timeout=30
        )
    if resp.status_code != 200:
        raise RuntimeError(f'上传返回状态码 {resp.status_code}: {resp.text[:200]}')
    data = resp.json()
    return data.get('url')


def sync_prescription_batch(data):
    resp = requests.post(
        'http://ofc-order-business.internal.jianke.com/svc/thirdOrderSyncPrescription/syncBatch',
        data=json.dumps(data),
        headers={"Content-Type": "application/json"},
        timeout=30
    )
    return resp.json()


class JdPrescription:
    def __init__(self, account, download_folder, csv_folder) -> None:
        if not download_folder:
            raise ValueError('download_folder 未配置')
        self.account = account
        username = account.get('username')
        account_identifier = username or account.get('shopName') or 'default'
        self.download_folder, self.csv_folder = self._account_workspace(
            base_download=download_folder,
            base_csv=csv_folder or download_folder,
            account_identifier=account_identifier,
        )
        os.makedirs(self.download_folder, exist_ok=True)
        os.makedirs(self.csv_folder, exist_ok=True)
        profile_key = self._safe_path_segment(account_identifier)
        self.browser = detection(f'jd_prescription_{profile_key}', download_dir=self.download_folder)
        self.driver = Driver(self.browser)
        self.current_csv = None

    @staticmethod
    def _normalize_order_code(value):
        text = str(value).strip().replace('\ufeff', '')
        if not text or text.lower() in {'nan', 'none'}:
            return ''
        if text.isdigit():
            return text
        if text.count('.') == 1:
            integer, decimal = text.split('.', 1)
            if integer.isdigit() and decimal and set(decimal) == {'0'}:
                return integer
        try:
            dec = Decimal(text)
            if dec == dec.to_integral_value():
                return str(dec.quantize(Decimal('1')))
        except (InvalidOperation, ValueError):
            pass
        return text

    @staticmethod
    def _safe_path_segment(value):
        text = str(value or '').strip()
        if not text:
            return 'default'
        text = re.sub(r'[<>:"/\\|?*\s]+', '_', text)
        text = re.sub(r'_+', '_', text).strip('_')
        return text or 'default'

    @classmethod
    def _account_workspace(cls, base_download, base_csv, account_identifier):
        account_key = cls._safe_path_segment(account_identifier)
        download_path = os.path.join(base_download, 'jd_prescription', account_key)
        csv_root = base_csv or base_download
        csv_path = os.path.join(csv_root, 'jd_prescription', account_key)
        return download_path, csv_path

    @staticmethod
    def _select_latest_downloaded_file(folder, filenames, mtime_provider=None):
        if not filenames:
            raise ValueError('未检测到本次下载文件')
        get_mtime = mtime_provider or os.path.getmtime
        candidates = [os.path.join(folder, name) for name in filenames]
        return max(candidates, key=get_mtime)

    @staticmethod
    def _should_wait_login_verification(current_url, page_source):
        url = str(current_url or '').lower()
        if 'passport' not in url and 'login' not in url:
            return False

        content = str(page_source or '').lower()
        verification_keywords = (
            'sms',
            'otp',
            'verification code',
            'one-time password',
            '\u77ed\u4fe1\u9a8c\u8bc1\u7801',
            '\u624b\u673a\u9a8c\u8bc1\u7801',
            '\u77ed\u4fe1\u6821\u9a8c\u7801',
        )
        return any(keyword in content for keyword in verification_keywords)

    def _wait_for_login_verification(self, timeout=180):
        if not self._should_wait_login_verification(
            current_url=getattr(self.browser, 'current_url', ''),
            page_source=getattr(self.browser, 'page_source', ''),
        ):
            return

        print('检测到登录验证码，等待手动验证完成...')
        WebDriverWait(self.browser, timeout, poll_frequency=2).until(
            lambda browser: not self._should_wait_login_verification(
                current_url=getattr(browser, 'current_url', ''),
                page_source=getattr(browser, 'page_source', ''),
            )
        )

    def login(self, username, password):
        self.browser.get('https://passport.shop.jd.com/login/index.action/jdm')
        time.sleep(2)
        self.driver.find_element('//input[@id="loginname"]').send_keys(username)
        self.driver.find_element('//input[@placeholder="请输入登录密码"]').send_keys(password)
        self.driver.find_element('//button[contains(@class,"password__submit")]').click()
        time.sleep(3)
        # 滑块验证，等待60s手动处理
        if self.driver.doesWebElementExist('//div[@id="passwordLoginSlideValidate"]'):
            print('检测到滑块验证，等待60s手动处理...')
            WebDriverWait(self.browser, 60).until_not(
                EC.presence_of_element_located((By.XPATH, '//div[@id="passwordLoginSlideValidate"]'))
            )

        self._wait_for_login_verification()

    def start(self):
        shop = self.account.get('shopName')
        print(f'开始处理店铺: {shop}')
        self.browser.get('https://rx.shop.jd.com/rx/rxInfo_list.action')
        time.sleep(3)
        if 'passport' in self.browser.current_url or 'login' in self.browser.current_url:
            print(f'店铺 {shop} 需要登录')
            self.login(self.account.get('username'), self.account.get('password'))
            time.sleep(3)
            self.browser.get('https://rx.shop.jd.com/rx/rxInfo_list.action')
            time.sleep(3)
        self.download_prescriptions()
        csv_path = self.export_csv()
        self.upload_prescriptions(csv_path=csv_path)

    def download_prescriptions(self):
        yesterday = (datetime.today() - timedelta(days=1)).strftime('%Y-%m-%d')
        # 通过JS设置日期值（WdatePicker控件）
        self.browser.execute_script(f'''
            document.querySelector('input[name="startAuditDate"]').value = "{yesterday}";
            document.querySelector('input[name="endAuditDate"]').value = "{yesterday}";
        ''')
        time.sleep(1)
        # 同步设置startDate/endDate（downLoadPics内部校验用）
        self.browser.execute_script(f'''
            document.querySelector('input[name="startDate"]').value = "{yesterday}";
            document.querySelector('input[name="endDate"]').value = "{yesterday}";
        ''')
        # 提交查询
        self.browser.execute_script('jQuery("#formQuery").attr("action","//rx.shop.jd.com/rx/rxInfo_list.action");jQuery("#formQuery").submit();')
        WebDriverWait(self.browser, 30).until(EC.presence_of_element_located((By.XPATH, '//table')))
        time.sleep(2)
        # 查询后页面刷新，重新设置日期
        self.browser.execute_script(f'''
            document.querySelector('input[name="startAuditDate"]').value = "{yesterday}";
            document.querySelector('input[name="endAuditDate"]').value = "{yesterday}";
            document.querySelector('input[name="startDate"]').value = "{yesterday}";
            document.querySelector('input[name="endDate"]').value = "{yesterday}";
        ''')
        time.sleep(1)
        # 记录下载前的文件列表
        before = set(os.listdir(self.download_folder)) if os.path.exists(self.download_folder) else set()
        # 点击批量下载处方
        self.browser.execute_script('downLoadPics();')
        # 等待下载完成
        new_files = self._wait_for_download(self.download_folder, before, timeout=600, ext='.zip')
        # 解压本次下载的处方图片ZIP到当天目录，避免历史图片干扰匹配
        day_folder = datetime.today().strftime('%Y%m%d')
        self.images_folder = os.path.join(self.download_folder, 'images', day_folder)
        if os.path.exists(self.images_folder):
            for old_name in os.listdir(self.images_folder):
                old_path = os.path.join(self.images_folder, old_name)
                if os.path.isdir(old_path):
                    shutil.rmtree(old_path, ignore_errors=True)
                else:
                    try:
                        os.remove(old_path)
                    except OSError:
                        pass
        else:
            os.makedirs(self.images_folder, exist_ok=True)

        extracted = 0
        for f in sorted(new_files, key=lambda x: os.path.getmtime(os.path.join(self.download_folder, x)), reverse=True):
            zip_path = os.path.join(self.download_folder, f)
            try:
                with zipfile.ZipFile(zip_path, 'r') as zf:
                    zf.extractall(self.images_folder)
                extracted += 1
                print(f'已解压: {f}')
            except zipfile.BadZipFile:
                print(f'ZIP文件损坏，已跳过: {f}')
        if extracted == 0:
            raise RuntimeError('未找到可解压的ZIP文件')
        print(f'本次图片目录: {self.images_folder}')
        print('处方图片下载完成')

    def export_csv(self):
        before = set(f for f in os.listdir(self.download_folder) if f.endswith('.csv'))
        self.browser.execute_script('exportRxInfoList(0);')
        new_csv_files = self._wait_for_download(self.download_folder, before, timeout=120, ext='.csv')
        csv_path = self._select_latest_downloaded_file(self.download_folder, new_csv_files)
        if os.path.normcase(os.path.abspath(self.csv_folder)) != os.path.normcase(os.path.abspath(self.download_folder)):
            target_path = os.path.join(self.csv_folder, os.path.basename(csv_path))
            shutil.copy2(csv_path, target_path)
            csv_path = target_path
        self.current_csv = csv_path
        print(f'CSV导出完成: {csv_path}')
        return csv_path

    def _wait_for_download(self, folder, before_set, timeout=300, ext=None):
        start_time = time.time()
        while time.time() - start_time < timeout:
            time.sleep(3)
            if not os.path.exists(folder):
                continue
            current = set(os.listdir(folder))
            new_files = current - before_set
            if ext:
                new_files = {f for f in new_files if f.endswith(ext)}
            # 排除正在下载的临时文件
            new_files = {f for f in new_files if not f.endswith(('.crdownload', '.tmp'))}
            if new_files:
                return new_files
        raise TimeoutError(f'下载超时 ({timeout}s)')

    def upload_prescriptions(self, csv_path=None):
        csv_path = csv_path or self.current_csv
        if not csv_path:
            csv_files = glob.glob(os.path.join(self.csv_folder, '*.csv'))
            if not csv_files:
                print('未找到CSV文件')
                return
            csv_path = max(csv_files, key=os.path.getmtime)
        print(f'读取CSV: {csv_path}')

        df = pd.read_csv(csv_path, encoding='gbk', dtype=str, keep_default_na=False)
        # col0=处方单号, col2=订单号
        order_map = {}
        for _, row in df.iterrows():
            order_id = self._normalize_order_code(row.iloc[2])
            prescription_number = str(row.iloc[0]).strip()
            if order_id and prescription_number:
                order_map[order_id] = prescription_number

        images_folder = getattr(
            self,
            'images_folder',
            os.path.join(self.download_folder, 'images', datetime.today().strftime('%Y%m%d'))
        )
        if not os.path.exists(images_folder):
            print('图片文件夹不存在')
            return

        batch = []
        for filename in os.listdir(images_folder):
            if not filename.lower().endswith(('.jpg', '.jpeg', '.png')):
                continue
            name_without_ext = os.path.splitext(filename)[0]
            # 文件名格式：三方单号-0
            parts = name_without_ext.rsplit('-', 1)
            third_order_code = self._normalize_order_code(parts[0])
            prescription_number = order_map.get(third_order_code)
            if not prescription_number:
                print(f'未找到订单号 {third_order_code} 对应的处方单号，跳过')
                continue
            file_path = os.path.join(images_folder, filename)
            try:
                img_url = upload_image(file_path)
                if not img_url or 'http' not in img_url:
                    print(f'上传失败: {filename}')
                    continue
            except Exception as e:
                print(f'上传异常: {filename}, {e}')
                continue

            batch.append({
                'thirdOrderCode': third_order_code,
                'prescriptionNumber': prescription_number,
                'prescriptionFile': [img_url],
                'platform': 'jd'
            })

            if len(batch) >= 1000:
                result = sync_prescription_batch(batch)
                print(f'批量提交 {len(batch)} 条: {result}')
                batch = []

        if batch:
            result = service.presriptionReport(batch)
            print(f'批量提交 {len(batch)} 条: {result}')

    def stop(self):
        print('JD处方签处理结束，关闭浏览器')
        self.browser.quit()


if __name__ == '__main__':
    config = read_config()
    accounts = config.get('accounts', [])
    download_folder = config.get('download_folder')
    csv_folder = config.get('csv_folder')
    for account in accounts:
        jd = JdPrescription(account, download_folder, csv_folder)
        try:
            jd.start()
        except Exception as e:
            print(f"店铺 {account.get('shopName')} 处理失败: {e}")
            service.rpawxwebhook('京东', account.get('shopName'))
        finally:
            jd.stop()
