# -*- coding: utf-8 -*-
import sys
import os
import time
curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)
import re
import rpa as r
import pandas as pd
import requests
import json
from common.utils import base
from common.utils import crypto
from common.service import service
from common.utils.tagui import Tagui

gl_firstimageid = ''
run_type = 'prod'
platform = 3
pdd_file = os.path.join(os.getcwd(), 'data', 'pdd.xlsx')
def read_files(excel):
    """
    读取文件
    """
    dfs = pd.read_excel(excel, dtype=str, header=0)
    return dfs


def write_files(excel, dfs: pd.DataFrame):
    """
    写入文件
    """
    with pd.ExcelWriter(excel) as writer:
        dfs.to_excel(writer, index=False, header=True)

# def checkDevTools():
#     r.dom('document.oncontextmenu = function () {return false;};')
#     r.dom('document.onkeydown = function (e) {if (e.keyCode === 123) {return false;}};')

# def waitThirdplatform(keywordinurl, timeout = 120):
#     while(True):
#         if  keywordinurl in  r.url():
#             return True
#         timeout = timeout - 1
#         time.sleep(1)
#         if timeout < 0:
#             return False
def init():
    """
    初始化
    """
    r.init(visual_automation=True)
    # r.init()
    r.error(True)
    r.timeout(20)
    auto()

def waitForEle(ele, timeout=10):
    while True:
        if r.exist(ele):
            return True
        r.wait(1)
        timeout = timeout - 1
        if timeout < 0:
            return False
  
# def not_remember_password(xpath):
#     r.dom('document.evaluate(\'{}\',document).iterateNext().setAttribute("autocomplete", "new-password");'.format(xpath))

def get_images(product_dd):
    """
    获取商品图片
    """
    data = requests.get('https://fe-acgi.jianke.com/v3/products/' + str(product_dd))
    content = data.content.decode('utf-8')
    json_data = json.loads(content)
    images = json_data['mainData']['images']
    return list(map(lambda image: image['smaImageUrl'], images))


def get_product_images(product_id):
    data = requests.get('http://app-gateway-v3.internal.jianke.com/details/api/app/mainData/'+str(product_id))
    content = data.content.decode('utf-8')
    json_data = json.loads(content)
    images = json_data['images']
    use_images = list(filter(lambda image: ('isAppDisplay' not in image or image['isAppDisplay'] !=1) and ('imageUsage' not in image or image['imageUsage'] !=3 and image['imageUsage'] !=4 and image['imageUsage'] !=5), images))
    return list(map(lambda image: image['imageUrl'] if 'http' in image['imageUrl'] else 'https://img.tianditao.com'+image['imageUrl'] + '?x-oss-process=style/img800', use_images))


def rx_stream(df):
    """
    处方药-处理
    """
    product_id, title, pizhun_num, brand, drug_name, tongyongming, datelimit, drug_specs, use_fn = df[0], df[1], df[7], df[8], df[10], df[12], df[13], df[14], df[21]
    # bianpin = brand + ' ' + tongyongming + ' ' +  drugSpecs + ' ' + pizhunNum
    biaopin = brand + ' ' + tongyongming
    r.click('//div[@class="standard-title"]/./following-sibling::div//input')
    r.wait(1)
    # r.clipboard(bianpin)
    # //div[@data-testid="beast-core-portal-main"]//ul//li[contains(.,"弥凝") and contains(.,"醋酸去氨加压素片") and contains(.,"0.1mg*30片") and contains(.,"国药准字J20150118")]
    r.type('//div[@class="standard-title"]/./following-sibling::div//input', biaopin)
    xpath = '//div[@data-testid="beast-core-portal-main"]//ul//li[contains(.,"' + brand + '") and contains(.,"' + tongyongming + '") and contains(.,"' + drug_specs + '") and contains(.,"' + pizhun_num + '")]'
    if not r.exist(xpath):
        return False
    r.click(xpath)
    r.wait(1)
    r.click('//button[@data-e2e-id="e2e-publish-button"]')
    r.wait(2)
    upload(product_id)
    r.wait(2)
    r.type('//div[@class="title-label"]//input', '[clear]' + title)
    return True


def otc_stream(df):
    """
    OTC药品-处理
    """
    otc_continue = True
    print("OTC类别处理")
    product_id, title, pizhun_num, brand, drug_name, drug_common_name, datelimit, drug_specs, dosage, use_fn = df[0], df[1], df[7], df[8], df[10], df[12], df[13], df[14], df[20], df[21]

    # 根据所搜框提示语进行搜索
    search_tishici = r.read('//div[@class="category-search-standard-v2"]//div[@data-testid="beast-core-input"]//input/@placeholder')
    r.click('//div[@class="category-search-standard-v2"]//div[@data-testid="beast-core-input"]//input')
    if "批准文号" in search_tishici:
        r.type('//div[@class="category-search-standard-v2"]//div[@data-testid="beast-core-input"]//input', '[clear]' + pizhun_num)
    else:
        r.type('//div[@class="category-search-standard-v2"]//div[@data-testid="beast-core-input"]//input', '[clear]' + brand + ' ' + drug_common_name)
    r.wait(1)

    # 根据搜索出来的结果进行选择（匹配品牌、通用名、规格、批准文号）如果没有是暂无匹配标品则不再搜索
    find_product_li = r.read('//div[@data-testid="beast-core-input-autoComplete-dropdown"]//div[@data-testid="beast-core-portal-main"]//li[1]')
    if find_product_li == "暂无匹配标品":
        r.click('//div[@class="category-search-standard-v2"]//div[@data-testid="beast-core-input"]//input/../div')
    else:
        if "批准文号" in search_tishici:
            if r.exist('//div[@data-testid="beast-core-input-autoComplete-dropdown"]//div[@data-testid="beast-core-portal-main"]//li[contains(.,"' + pizhun_num + '")]'):
                r.click('//div[@data-testid="beast-core-input-autoComplete-dropdown"]//div[@data-testid="beast-core-portal-main"]//li[contains(.,"' + pizhun_num + '")]')
            else:
                r.click('//div[@class="category-search-standard-v2"]//div[@data-testid="beast-core-input"]//input/../div')
        else:
            if r.exist('//div[@data-testid="beast-core-input-autoComplete-dropdown"]//div[@data-testid="beast-core-portal-main"]//li[contains(.,"' + brand + '") and contains(.,"' + drug_common_name + '") and contains(.,"' + drug_specs + '") and contains(.,"' + pizhun_num + '")]'):
                r.click('//div[@data-testid="beast-core-input-autoComplete-dropdown"]//div[@data-testid="beast-core-portal-main"]//li[contains(.,"' + brand + '") and contains(.,"' + drug_common_name + '") and contains(.,"' + drug_specs + '") and contains(.,"' + pizhun_num + '")]')
            else:
                r.click('//div[@class="category-search-standard-v2"]//div[@data-testid="beast-core-input"]//input/../div')
    r.wait(1)

    # 确认发布前校验必填信息
    if "批准文号" not in search_tishici:
        # 输入品牌
        if r.exist('//div[@class="propertys-area"]//label[contains(.,"品牌")]'):
            brand_val = r.read('//label[contains(.,"品牌")]/./following-sibling::div//input')
            if len(brand_val) == 0:
                print("品牌")
                r.click('//div[@class="propertys-area"]//label[contains(.,"品牌")]/./following-sibling::div//input')
                r.type('//div[@class="propertys-area"]//label[contains(.,"品牌")]/./following-sibling::div//input', '[clear]' + brand)
                r.wait(1)
                r.click('//ul[@role="listbox"]//li[@role="option"][1]')
                r.wait(1)
        # 药品通用名
        if r.exist('//div[@class="propertys-area"]//label[contains(.,"药品通用名")]'):
            drug_common_name_val = r.read('//div[@class="propertys-area"]//label[contains(.,"药品通用名")]/../div//input')
            if len(drug_common_name_val) == 0:
                print("药品通用名")
                r.click('//div[@class="propertys-area"]//label[contains(.,"药品通用名")]/../div//input')
                r.type('//div[@class="propertys-area"]//label[contains(.,"药品通用名")]/../div//input', '[clear]' + drug_common_name)
                r.wait(1)
        # 输入药品规格
        if r.exist('//div[@class="propertys-area"]//label[contains(.,"药品规格")]'):
            drug_specs_val = r.read('//div[@class="propertys-area"]//label[contains(.,"药品规格")]/../div//input')
            if len(drug_specs_val) == 0:
                print("药品规格")
                r.click('//div[@class="propertys-area"]//label[contains(.,"药品规格")]/../div//input')
                r.type('//div[@class="propertys-area"]//label[contains(.,"药品规格")]/../div//input', '[clear]' + drug_specs)
                r.wait(1)
    # 输入批准文号
    if r.exist('//div[@class="propertys-area"]//label[contains(.,"批准文号")]'):
        pizhun_num_val = r.read('//div[@class="propertys-area"]//label[contains(.,"批准文号")]/../div//input')
        if len(pizhun_num_val) == 0 or pizhun_num_val != pizhun_num:
            print("批准文号")
            r.click('//div[@class="propertys-area"]//label[contains(.,"批准文号")]/../div//input')
            r.type('//div[@class="propertys-area"]//label[contains(.,"批准文号")]/../div//input', '[clear]' + pizhun_num)
            r.wait(1)

    # 确认发布前校验必填信息
    r.click('//button[@data-e2e-id="e2e-publish-button"]')
    r.wait(2)

    # 判断点击确认发布该类商品按钮是否成功跳转
    click_wait = 0
    while 'https://mms.pinduoduo.com/goods/category' in r.url():
        click_wait = click_wait + 1
        if click_wait > 10:
            otc_continue = False
            break
        r.wait(1)

    if not otc_continue:
        return False

    print("1-基本信息")

    # 1-基本信息-商品轮播图
    upload(product_id)
    r.wait(1)

    # 1-基本信息-商品标题
    print("1-基本信息-商品标题")
    r.type('//div[@class="goods-basic-line title"]//div[@class="title-label"]//input', '[clear]' + title)

    # 1-基本信息-商品属性
    print("1-基本信息-商品属性")
    # 品牌
    brand_val = r.read('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"品牌")]/../../following-sibling::div//input')
    if len(brand_val) == 0:
        r.click('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"品牌")]/../../following-sibling::div//input')
        r.wait(1)
        r.type('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"品牌")]/../../following-sibling::div//input', brand)
        r.wait(1)
        r.click('//ul[@role="listbox"]//li[@role="option"][1]')
        r.wait(1)
    # 批准文号
    pizhun_num_val = r.read('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"批准文号")]/../../following-sibling::div//input')
    if len(pizhun_num_val) == 0:
        r.type('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"批准文号")]/../../following-sibling::div//input', pizhun_num)
        r.wait(1)
    # 药品名称
    drug_name_val = r.read('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"药品名称")]/../../following-sibling::div//input')
    if len(drug_name_val) == 0:
        r.type('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"药品名称")]/../../following-sibling::div//input', drug_name)
        r.wait(1)
    # 药品通用名
    drug_common_name_val = r.read('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"药品通用名")]/../../following-sibling::div//input')
    if len(drug_common_name_val) == 0:
        r.type('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"药品通用名")]/../../following-sibling::div//input', drug_common_name)
        r.wait(1)
    # 有效期
    datelimit_val = r.read('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"有效期")]/../../following-sibling::div//input')
    if len(datelimit_val) == 0:
        r.type('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"有效期")]/../../following-sibling::div//input', datelimit)
        r.wait(1)
    # 药品规格
    drug_specs_val = r.read('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"药品规格")]/../../following-sibling::div//input')
    if len(drug_specs_val) == 0:
        r.type('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"药品规格")]/../../following-sibling::div//input', drug_specs)
        r.wait(1)
    # 使用剂量
    dosage_val = r.read('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"使用剂量")]/../../following-sibling::div//input')
    if len(dosage_val) == 0:
        r.type('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"使用剂量")]/../../following-sibling::div//input', dosage)
        r.wait(1)
    # 用法
    yongfa_val = r.read('//label[contains(.,"用法")]/../../following-sibling::div//input')
    if yongfa_val == '' or len(yongfa_val) == 0:
        r.click('//label[contains(.,"用法")]/../../following-sibling::div//input')
        r.wait(1)
        r.type('//label[contains(.,"用法")]/../../following-sibling::div//input', use_fn)
        r.wait(1)
        r.click('//ul[@role="listbox"]//li[@role="option" and .="' + use_fn + '"]')
        r.wait(1)

    #剩余保质期
    messdata_val = r.read('//label[contains(.,"剩余保质期")]/../../following-sibling::div//input')
    if yongfa_val == '' or len(messdata_val) == 0:
        r.click('//label[contains(.,"剩余保质期")]/../../following-sibling::div//input')
        r.wait(1)
        r.click('//ul[@role="listbox"]//li[@role="option" and .="6个月及以上"]')
        r.wait(1)
    return otc_continue


def baojian_stream(df):
    """
    保健食品-处理
    """
    product_id, title, shipin_type, pizhun_num, brand, drug_name, datelimit, drug_specs, madein, use_fn = df[0], df[1], df[6], df[7], df[8], df[10], df[13], df[14], df[15], df[21]
    r.click('//div[@class="propertys-area"]//label[contains(.,"营养食品类型")]/../div//input')
    r.type('//div[@class="propertys-area"]//label[contains(.,"营养食品类型")]/../div//input', shipin_type)
    r.click('//ul[@role="listbox"]//li[@role="option"][1]')
    if r.exist('//div[@class="propertys-area"]//label[contains(.,"保健品批准文号")]'):
        r.type('//div[@class="propertys-area"]//label[contains(.,"保健品批准文号")]/../div//input', pizhun_num)
    r.wait(1)
    r.click('//button[@data-e2e-id="e2e-publish-button"]')
    r.wait(2)
    upload(product_id)
    r.wait(2)
    r.type('//div[@class="title-label"]//input', '[clear]' + title)

    r.click('//label[contains(.,"品牌")]/./following-sibling::div//input')
    r.type('//label[contains(.,"品牌")]/./following-sibling::div//input', brand)
    r.wait(2)
    r.click('//ul[@role="listbox"]//li[@role="option"][1]')
    # todo 生产日期
    r.click('//input[@label="生产日期"]')
    r.click('//td[contains(@class,"RPR_today")]')

    r.type('//input[@label="保质期"]', datelimit)

    r.click('//label[contains(.,"产地")]/./following-sibling::div//input')
    r.type('//label[contains(.,"产地")]/./following-sibling::div//input', madein)
    r.click('//ul[@role="listbox"]//li[@role="option"][1]')
    return True


def yiliaoqixie_stream(df):
    """
    器械保健-处理
    """
    product_id, title, pizhun_num, brand = df[0], df[1], df[7], df[8]
    if r.exist('//div[@class="propertys-area"]//label[contains(.,"注册证号")]'):
        r.type('//div[@class="propertys-area"]//label[contains(.,"注册证号")]/../div//input', pizhun_num)
    r.wait(1)
    r.click('//button[@data-e2e-id="e2e-publish-button"]')
    r.wait(2)
    upload(product_id)

    r.type('//div[@class="title-label"]//input', '[clear]' + title)

    r.click('//label[contains(.,"品牌")]/./following-sibling::div//input')
    r.wait(1)
    r.type('//label[contains(.,"品牌")]/./following-sibling::div//input', brand)
    r.wait(1)
    r.click('//ul[@role="listbox"]//li[@role="option"][1]')
    return True


def audit_goods_stream(df):
    """
    成人用品-处理
    """
    product_id, title, pizhun_num, brand = df[0], df[1], df[7], df[8]
    r.click('//button[@data-e2e-id="e2e-publish-button"]')
    r.wait(2)
    upload(product_id)
    r.type('//div[@class="title-label"]//input', '[clear]' + title)
    r.click('//label[contains(.,"品牌")]/./following-sibling::div//input')
    r.wait(1)
    r.type('//label[contains(.,"品牌")]/./following-sibling::div//input', brand)

    if r.exist('//input[@label="医疗器械注册证号"]'):
        r.type('//input[@label="医疗器械注册证号"]', pizhun_num)
    return True


def upload(product_id):
    """
    上传轮播图
    """
    while not r.exist('//div[@class="goods-basic-container"]//div[@class="goods-basic-line carouse"]//div[@class="uploadImgEnter"]'):
        r.wait(1)

    print("1-基本信息-商品轮播图")
    r.dom('window.onbeforeunload = function() {};')



    # 限制只能上传10张图片
    images = get_product_images(product_id)
    if len(images) > 10:
        images = images[:10]

    # 预览图
    global gl_firstimageid
    gl_firstimageid = images[0]

    # 上传图片
    for image in images:
        # r.click('//button[.="本地上传"]')
        # r.wait(2)

        # r.click('//button[.="选择图片"]')
        r.click('//div[@class="goods-basic-container"]//div[@id="picture"]//div[@class="uploadImgEnter"][1]')
        r.wait(1)
        r.clipboard(image)
        r.keyboard('[ctrl]v')
        r.wait(1)

        r.keyboard('[enter]')
        r.wait(1)

        # r.exist('//div[contains(@class,"upload-file-status")]')
        # while True:
        #     text = r.read('//div[contains(@class,"upload-file-status")]')
        #     if "上传中" in text:
        #         continue
        #     if "上传失败" in text:
        #         r.click('//div[contains(@class,"upload-file-status")]/parent::*/parent::*/parent::*//div[.="关闭"]')
        #         break
        #     break
        r.wait(2)

    # 上传完成
    # r.click('//button[contains(.,"确认")]')


def auto():
    """
    商品自动上架
    """
    print("开始商品自动上架-->")
    r.url('https://mms.pinduoduo.com/home')
    waitForEle('//div[@id="__next"]', 60 * 2)
    dfs = read_files(pdd_file)
    row = -1
    i = 0
    for df in dfs.values:
        try:
            row = row + 1
            # 已上架商品跳过处理
            if "是否上传" in dfs.columns and dfs.at[row, "是否上传"] == "上传成功":
                continue
            product_id, title, first_catalog, second_catalog, third_catalog, fourth_catalog = df[0], df[1], df[2], df[3], df[4], df[5]
            yongfa_specs, guige, storage, pindan_price, single_price, discount = df[22], df[23], df[24], df[25], df[26], df[27]
            i = i + 1
            print("上架第" + str(i) + "个商品：" + title)
            r.url('https://mms.pinduoduo.com/goods/category')
            r.wait(1)

            # 选择商品分类
            r.exist('//div[@class="cate-container"]')
            r.click('//div[@class="cate-container"]/div[1]//div[contains(@class, "all-items-container")]//li[contains(.,"' + first_catalog + '")]')
            r.wait(1)
            if str(second_catalog) != 'nan':
                r.click('//div[@class="cate-container"]/div[2]//div[contains(@class, "all-items-container")]//li[contains(.,"' + second_catalog + '")]')
                r.wait(1)
            if str(third_catalog) != 'nan':
                r.click('//div[@class="cate-container"]/div[3]//div[contains(@class, "all-items-container")]//li[contains(.,"' + third_catalog + '")]')
                r.wait(1)
            if str(fourth_catalog) != 'nan':
                r.click('//div[@class="cate-container right"]/div[4]//div[contains(@class, "all-items-container")]//li[contains(.,"' + fourth_catalog + '")]')
                r.wait(1)

            if 'OTC' in first_catalog:
                otc_continue = otc_stream(df)
                if not otc_continue:
                    continue
            elif '处方' in first_catalog:
                rx_continue = rx_stream(df)
                if not rx_continue:
                    continue
            elif '保健食品' in first_catalog:
                baojian_continue = baojian_stream(df)
                if not baojian_continue:
                    continue
            elif '器械保健' in first_catalog:
                yiliaoqixie_continue = yiliaoqixie_stream(df)
                if not yiliaoqixie_continue:
                    continue
            elif '成人用品' in first_catalog:
                audit_goods_continue = audit_goods_stream(df)
                if not audit_goods_continue:
                    continue

            print("2-规格与库存")
            if '处方' in first_catalog:
                num = "".join(list(filter(str.isdigit, guige)))
                r.type('//input[@placeholder= "自定义包装数量"]', num)
            else:
                print("2-规格与库存-商品规格")
                r.click('//button[contains(.,"添加规格类型")]')
                r.wait(1)
                r.click('//input[@placeholder= "规格类型1"]')
                r.wait(1)
                r.click('//div[contains(@class,"dropdownMain")]//ul/li[contains(.,"' + yongfa_specs + '")]')
                r.wait(1)
                r.type('//input[@placeholder= "请输入规格名称"]', guige)
                r.wait(1)

            # 2 规格与库存-价格及库存
            print("2-规格与库存-价格及库存")
            r.type('//td[contains(@class, "sku-input")][1]//input', '[clear]' + storage)
            r.wait(1)
            r.type('//td[contains(@class, "sku-input")][2]//input', '[clear]' + pindan_price)
            r.wait(1)
            r.type('//td[contains(@class, "sku-input")][3]//input', '[clear]' + single_price)
            r.wait(1)
            r.type('//td[contains(@class, "sku-input")][4]//input', '[clear]' + product_id)
            r.wait(1)
            r.type('//div[@class="sn-content"]//input', '[clear]' + product_id)
            r.wait(1)

            # 2 规格与库存-价格及库存-预览图
            r.click('//td[contains(@class, "sku-preview-cell")]//span')
            r.wait(0.5)
            r.exist('//div[@data-testid="beast-core-modal-inner"]')
            r.wait(0.5)
            r.click('//div[@data-testid="beast-core-modal-inner"]//button[contains(.,"本地上传")]')
            r.wait(1)
            r.click('//div[@data-testid="beast-core-modal-inner"]//button[contains(.,"选择图片")]')
            r.wait(1)
            r.clipboard(gl_firstimageid)
            r.keyboard('[ctrl]v')
            r.wait(1)
            r.keyboard('[enter]')
            waitTime = 10
            while True:
                if r.exist('//div[@data-testid="beast-core-card"]//label[@data-checked="true"]'):
                    break
                r.wait(1)
                waitTime = waitTime - 1
                if waitTime <= 0:
                    raise Exception ("等待图片上传超时")
            r.wait(1)
            r.click('//button[contains(.,"确认")]')
            # r.type('//input[@placeholder= "请输入图片名称"]', gl_firstimageid)
            # r.wait(1)
            # r.click('//div[contains(@class, "suffixWrapper") and .="查询"]/div')
            # r.wait(1)
            # r.exist('//div[contains(@class, "MmsUiMaterialModal___cardBox")]')
            # r.click('//div[contains(@data-testid, "beast-core-card")][1]')
            # r.wait(1)
            # r.click('//button[contains(.,"确认")]')
            # r.wait(1)

            # 2 规格与库存-满减折扣
            print("2-规格与库存-满减折扣")
            r.type('//input[@data-tracking-viewid="count_discount"]', '[clear]' + discount)
            r.wait(1)

            # 提交上架或者保存草稿
            if run_type == "tst":
                print("保存草稿")
                print("")
                r.click('//div[@class="goods-footer"]/button[contains(.,"保存草稿")]')
                r.wait(1)
                r.click('//div[@data-testid="beast-core-modal-inner"]//button')
                r.wait(2)
            else:
                print("提交并上架")
                print("")
                r.click('//div[@class="goods-footer"]/button[contains(.,"提交并上架")]')
                r.wait(1)
                # 执行提交时使用该段代码
                submit_wait = 0
                while 'success' not in r.url():
                    submit_wait = submit_wait + 1
                    if submit_wait > 20:
                        break
                    r.wait(1)

            # 回写商品上架结果
            dfs.loc[row, "是否上传"] = "上传成功"
            write_files(pdd_file, dfs=dfs)
        except Exception as e:
            print(e)

    r.close()

# def login():
#     account_token = base.getParamsToken(r.url(), 'redirectUrl')
#     # checkDevTools()
#     r.wait(1)
#     r.click('//div[contains(@class,"last-item")]')
#     username , password = crypto.getLoginData(account_token)
#     not_remember_password('//input[@id="passwordId"]')
#     r.type('//input[@id="usernameId"]','[clear]' + username)
#     r.type('//input[@id="passwordId"]', '[clear]' + password)
#     r.wait(1)
#     r.click('//button[@data-testid = "beast-core-button"]')
#     waitForEle('//div[@id="__next"]', 60 * 2)



# def checklogin():
#     r.url('http://rpa-ui.internal.jianke.com/?platform={}'.format(platform))
#     waitThirdplatform('pinduoduo', 60 * 2)
#     r.wait(3)
#     if not r.present('//div[@id="__next"]'):
#         login()
#     auto()

if __name__ == '__main__':
    init()
