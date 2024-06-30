__version__ = '1.0.0'

# -*- coding: utf-8 -*-

import re
import rpa as r
import pandas as pd
import requests
import json
# import xlrd

username = '技术测试专用'
password = 'jianke@123'
gl_firstimageid = ''


def read_files(excel):
    # wb = xlrd.open_workbook(excel)
    dfs = pd.read_excel(excel, dtype=str, header=0, engine='openpyxl')
    return dfs


def write_files(excel, dfs: pd.DataFrame):
    with pd.ExcelWriter(excel) as writer:
        dfs.to_excel(writer, index=False, header=True)


def init():
    r.init(visual_automation=True)
    r.error(True)
    r.timeout(20)
    auto()


def login():
    r.click('//div[contains(@class,"last-item")]')
    r.type('usernameId', '[clear]' + username)
    r.type('passwordId', '[clear]' + password)
    r.click('//button[@data-testid = "beast-core-button"]')


def get_images(product_dd):
    data = requests.get('https://fe-acgi.jianke.com/v3/products/' + str(product_dd))
    content = data.content.decode('utf-8')
    json_data = json.loads(content)
    images = json_data['mainData']['images']
    return list(map(lambda image: image['smaImageUrl'], images))


def rx_stream(df):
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
    r.click('//div[@class="bottom"]/button')
    r.wait(2)
    upload(product_id)
    r.wait(2)
    r.type('//div[@class="title-label"]//input', '[clear]' + title)
    return True


def otc_stream(df):
    print("OTC类别处理-->")
    product_id, title, pizhun_num, brand, drug_name, drug_common_name, datelimit, drug_specs, use_fn = df[0], df[1], df[7], df[8], df[10], df[12], df[13], df[14], df[21]

    print("查询标品")
    r.click('//div[@class="category-search-standard-v2"]//div[@data-testid="beast-core-input"]//input')
    r.type('//div[@class="category-search-standard-v2"]//div[@data-testid="beast-core-input"]//input', '[clear]' + title)
    r.wait(1)
    if r.exist('//div[@data-testid="beast-core-input-autoComplete-dropdown"]//div[@data-testid="beast-core-portal-main"]//li[contains(.,"' + title + '")]'):
        r.click('//div[@data-testid="beast-core-input-autoComplete-dropdown"]//div[@data-testid="beast-core-portal-main"]//li[1]')
        r.wait(1)       
    else:
        r.click('//div[@class="category-search-standard-v2"]//div[@data-testid="beast-core-input"]//input/../div')
    
    print("检查标品查询带出的信息")

    if r.exist('//div[@class="propertys-area"]//label[contains(.,"品牌")]'):
        brand_val = r.read('//label[contains(.,"品牌")]/./following-sibling::div//input')
        if len(brand_val) == 0:
            print("品牌")
            r.click('//div[@class="propertys-area"]//label[contains(.,"品牌")]/./following-sibling::div//input')
            r.type('//div[@class="propertys-area"]//label[contains(.,"品牌")]/./following-sibling::div//input', brand)
            r.wait(1)
            r.click('//ul[@role="listbox"]//li[@role="option"][1]')
            r.wait(1)

    if r.exist('//div[@class="propertys-area"]//label[contains(.,"药品通用名")]'):
        drug_common_name_val = r.read('//div[@class="propertys-area"]//label[contains(.,"药品通用名")]/../div//input')
        if len(drug_common_name_val) == 0:
            print("药品通用名")
            r.click('//div[@class="propertys-area"]//label[contains(.,"药品通用名")]/../div//input')
            r.type('//div[@class="propertys-area"]//label[contains(.,"药品通用名")]/../div//input', drug_common_name)
            r.wait(1)   

    if r.exist('//div[@class="propertys-area"]//label[contains(.,"药品规格")]'):
        drug_specs_val = r.read('//div[@class="propertys-area"]//label[contains(.,"药品规格")]/../div//input')
        if len(drug_specs_val) == 0:
            print("药品规格")
            r.click('//div[@class="propertys-area"]//label[contains(.,"药品规格")]/../div//input')
            r.type('//div[@class="propertys-area"]//label[contains(.,"药品规格")]/../div//input', drug_specs)
            r.wait(1)

    if r.exist('//div[@class="propertys-area"]//label[contains(.,"批准文号")]'):
        pizhun_num_val = r.read('//div[@class="propertys-area"]//label[contains(.,"批准文号")]/../div//input')
        if len(pizhun_num_val) == 0 or pizhun_num_val != pizhun_num:
            print("批准文号")
            r.click('//div[@class="propertys-area"]//label[contains(.,"批准文号")]/../div//input')
            r.type('//div[@class="propertys-area"]//label[contains(.,"批准文号")]/../div//input', pizhun_num)
            r.wait(1)
        
    r.click('//div[@class="bottom"]/button')
    r.wait(2)

    upload(product_id)
    r.wait(2)

    # 商品标题
    r.type('//div[@class="goods-basic-line title"]//div[@class="title-label"]//input', '[clear]' + title)

    # 商品属性
    brand_val = r.read('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"品牌")]/../../following-sibling::div//input')
    if len(brand_val) == 0:
        r.click('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"品牌")]/../../following-sibling::div//input')
        r.wait(1)
        r.type('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"品牌")]/../../following-sibling::div//input', brand)
        r.wait(1)     
        r.click('//ul[@role="listbox"]//li[@role="option"][1]')
        r.wait(1)

    pizhun_num_val = r.read('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"批准文号")]/../../following-sibling::div//input')
    if len(pizhun_num_val) == 0:
        r.type('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"批准文号")]/../../following-sibling::div//input', pizhun_num)
        r.wait(1)        

    drug_name_val = r.read('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"药品名称")]/../../following-sibling::div//input')
    if len(drug_name_val) == 0:
        r.type('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"药品名称")]/../../following-sibling::div//input', drug_name)
        r.wait(1)

    drug_common_name_val = r.read('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"药品通用名")]/../../following-sibling::div//input')
    if len(drug_common_name_val) == 0:
        r.type('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"药品通用名")]/../../following-sibling::div//input', drug_common_name)
        r.wait(1)

    datelimit_val = r.read('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"有效期")]/../../following-sibling::div//input')
    if len(datelimit_val) == 0:
        r.type('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"有效期")]/../../following-sibling::div//input', datelimit)
        r.wait(1)

    drug_specs_val = r.read('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"药品规格")]/../../following-sibling::div//input')
    if len(drug_specs_val) == 0:
        r.type('//div[@class="goods-basic-line goods-property"]//div[@class="goods-propertys"]//label[contains(.,"药品规格")]/../../following-sibling::div//input', drug_specs)
        r.wait(1)                 

    yongfa_val = r.read('//label[contains(.,"用法")]/../../following-sibling::div//input')
    print(yongfa_val)
    if yongfa_val == '':
        r.click('//label[contains(.,"用法")]/../../following-sibling::div//input')
        r.wait(2)
        r.type('//label[contains(.,"用法")]/../../following-sibling::div//input', use_fn)        
        r.wait(2)
        r.click('//ul[@role="listbox"]//li[@role="option" and .="' + use_fn + '"]')


def baojian_stream(df):
    product_id, title, shipin_type, pizhun_num, brand, drug_name, datelimit, drug_specs, madein, use_fn = df[0], df[1], df[6], df[7], df[8], df[10], df[13], df[14], df[15], df[21]
    r.click('//div[@class="propertys-area"]//label[contains(.,"营养食品类型")]/../div//input')
    r.type('//div[@class="propertys-area"]//label[contains(.,"营养食品类型")]/../div//input', shipin_type)
    r.click('//ul[@role="listbox"]//li[@role="option"][1]')
    if r.exist('//div[@class="propertys-area"]//label[contains(.,"保健品批准文号")]'):
        r.type('//div[@class="propertys-area"]//label[contains(.,"保健品批准文号")]/../div//input', pizhun_num)
    r.wait(1)
    r.click('//div[@class="bottom"]/button')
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


def yiliaoqixie_stream(df):
    product_id, title, pizhun_num, brand = df[0], df[1], df[7], df[8]
    if r.exist('//div[@class="propertys-area"]//label[contains(.,"注册证号")]'):
        r.type('//div[@class="propertys-area"]//label[contains(.,"注册证号")]/../div//input', pizhun_num)
    r.wait(1)
    r.click('//div[@class="bottom"]/button')
    r.wait(2)
    upload(product_id)

    r.type('//div[@class="title-label"]//input', '[clear]' + title)

    r.click('//label[contains(.,"品牌")]/./following-sibling::div//input')
    r.wait(1)
    r.type('//label[contains(.,"品牌")]/./following-sibling::div//input', brand)
    r.wait(1)
    r.click('//ul[@role="listbox"]//li[@role="option"][1]')


def audit_goods_stream(df):
    product_id, title, pizhun_num, brand = df[0], df[1], df[7], df[8]
    r.click('//div[@class="bottom"]/button')
    r.wait(2)
    upload(product_id)
    r.type('//div[@class="title-label"]//input', '[clear]' + title)
    r.click('//label[contains(.,"品牌")]/./following-sibling::div//input')
    r.wait(1)
    r.type('//label[contains(.,"品牌")]/./following-sibling::div//input', brand)

    if r.exist('//input[@label="医疗器械注册证号"]'):
        r.type('//input[@label="医疗器械注册证号"]', pizhun_num)


def upload(product_id):
    r.wait(1)
    while not r.exist('//div[@class="goods-basic-container"]//div[@class="goods-basic-line carouse"]//div[@class="uploadImgEnter"]'):
        r.wait(1)
    print("上传商品轮播图-->")

    if is_alert_present():
        r.browser.switch_to.alert.accept()
    r.wait(1)

    # r.mouse('down')
    # r.mouse('up')
    # r.dom('window.onbeforeunload = function() {};')
    # r.dom('window.scroll(0,300);')

    r.click('//div[@class="goods-basic-container"]//div[@class="goods-basic-line carouse"]//div[@class="uploadImgEnter"][1]')
    print("上传图片")
    r.wait(1)

    images = get_images(product_id)
    global gl_firstimageid
    firstimage = images[0].split('?')[0]
    gl_firstimageid = re.findall(r'[^/]+(?!.*\/)', firstimage)[0]
    for image in images:
        r.click('//button[.="本地上传"]')
        r.wait(2)
        print("本地上传")
        r.click('//button[.="选择图片"]')
        print("选择图片")
        r.clipboard(image)
        r.keyboard('[ctrl]v')
        r.wait(2)
        r.keyboard('[enter]')
        r.wait(1)
        r.exist('//div[contains(@class,"upload-file-status")]')
        while True:
            text = r.read('//div[contains(@class,"upload-file-status")]')
            if "上传中" in text:
                continue
            if "上传失败" in text:
                r.click('//div[contains(@class,"upload-file-status")]/parent::*/parent::*/parent::*//div[.="关闭"]')
                break
            break
        r.wait(2)
    r.click('//button[contains(.,"确认")]')


def auto():
    print("开始自动上架-->")
    dfs = read_files('pdd.xlsx')
    row = -1
    i = 0
    for df in dfs.values:
        try:
            row = row + 1           
            if "是否上传" in dfs.columns and dfs.at[row, "是否上传"] == "上传成功":
                continue
            product_id, title, first_catalog, second_catalog, third_catalog, fourth_catalog = df[0], df[1], df[2], df[3], df[4], df[5]
            yongfa_specs, guige, storage, pindan_price, single_price, discount = df[22], df[23], df[24], df[25], df[26], df[27]
            i = i + 1
            print("上架第" + str(i) +"个商品：" + title)
            r.url('https://mms.pinduoduo.com/goods/category')
            r.wait(1)
            if is_alert_present():
                r.browser.switch_to.alert.accept()
            r.wait(1)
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
                otc_stream(df)
            elif '处方' in first_catalog:
                iscontinue = rx_stream(df)
                if not iscontinue:
                    continue
            elif '保健食品' in first_catalog:
                baojian_stream(df)
            elif '器械保健' in first_catalog:
                yiliaoqixie_stream(df)
            elif '成人用品' in first_catalog:
                audit_goods_stream(df)

            # guige
            # document.evaluate('//input[@placeholder= "规格类型1"]',document).iterateNext().click()
            if '处方' in first_catalog:
                num = "".join(list(filter(str.isdigit, guige)))
                r.type('//input[@placeholder= "自定义包装数量"]', num)
            else:
                r.click('//button[contains(.,"添加规格类型")]')
                r.wait(1)
                r.click('//input[@placeholder= "规格类型1"]')
                r.wait(1)
                r.click('//div[contains(@class,"dropdownMain")]//ul/li[contains(.,"' + yongfa_specs + '")]')
                r.wait(1)
                r.type('//input[@placeholder= "请输入规格名称"]', guige)
            # price
            r.type('//td[contains(@class, "sku-input")][1]//input', '[clear]' + storage)
            r.type('//td[contains(@class, "sku-input")][2]//input', '[clear]' + pindan_price)
            r.type('//td[contains(@class, "sku-input")][3]//input', '[clear]' + single_price)
            # r.type('//td[contains(@class, "sku-input")][4]//input', '[clear]' + product_id)
            r.type('//div[@class="sn-content"]//input', '[clear]' + product_id)
            r.type('//input[@label="满件折扣"]', '[clear]' + discount)

            # 预览图
            r.wait(1)
            r.click('//td[contains(@class, "sku-preview-cell")]//span')
            r.exist('//div[@data-testid="beast-core-modal-inner"]')
            print(gl_firstimageid)
            r.wait(2)
            r.type('//input[@placeholder= "请输入图片名称"]', gl_firstimageid)
            r.wait(1)
            r.click('//div[contains(@class, "suffixWrapper") and .="查询"]/div')
            r.exist('//div[contains(@class, "MmsUiMaterialModal___cardBox")]')
            r.click('//div[contains(@data-testid, "beast-core-card")][1]')
            r.click('//button[contains(.,"确认")]')
            r.wait(1)

            r.click('//div[@class="goods-footer"]/button[contains(.,"保存草稿")]')
            submit_wait = 0
            while 'success' not in r.url():
                submit_wait = submit_wait + 1
                if submit_wait > 20:
                    break
                r.wait(1)
            dfs.loc[row, "是否上传"] = "上传成功"
            write_files("pdd.xlsx", dfs=dfs)
        except Exception as e:
            print(e)


def is_alert_present():
    try:
        r.browser.switch_to.alert
        return True
    except Exception as e:
        return False


if __name__ == '__main__':
    init()
