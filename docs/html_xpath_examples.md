# HTML/XPath 元素识别与赋值案例

本文档整理 RPA 自动化中常用的 HTML 元素查找、点击、输入、读取、赋值写法，主要适用于当前项目里的 Selenium 和 TagUI 写法。

当前项目常见用法：

```python
# Selenium
self.driver.safe_click('//button[.="查询"]')
self.driver.find_element('//div[@attr-field-id="商品标题"]//input').send_keys(title)

# TagUI
r.click('//button[.="查询"]')
r.type('//div[@attr-field-id="商品标题"]//input', title)
```

## 1. XPath 基础规则

### 全页面查找元素

```xpath
//div
//input
//button
```

含义：从整个页面任意位置查找指定标签。

### 直接子元素

```xpath
//div/input
```

含义：查找 `div` 下面直接一层的 `input`。

能匹配：

```html
<div>
  <input />
</div>
```

不能匹配：

```html
<div>
  <span>
    <input />
  </span>
</div>
```

### 任意层级子元素

```xpath
//div//input
```

含义：查找 `div` 下面任意层级的 `input`。

能匹配：

```html
<div>
  <span>
    <input />
  </span>
</div>
```

记忆方式：

```text
//  从任意位置查找，或查找任意层级后代
/   只查找直接下一层
```

### 按属性查找

```xpath
//input[@id="username"]
//input[@name="phone"]
//input[@placeholder="请输入SPU"]
//div[@data-btm="c74711"]
```

### 按文字查找

```xpath
//button[.="查询"]
//span[.="发布商品"]
//div[.="商品标题"]
```

### 按包含文字查找

```xpath
//button[contains(.,"查询")]
//div[contains(.,"商品提交成功")]
```

适合文字前后可能有空格、换行、附加内容的情况。

### 按 class 包含查找

```xpath
//div[contains(@class,"auxo-modal-content")]
//td[contains(@class,"attr-column-field_price")]
```

前端 class 经常有多个值，例如：

```html
<div class="ecom-g-select-selector active"></div>
```

此时不要写：

```xpath
//div[@class="ecom-g-select-selector"]
```

更推荐：

```xpath
//div[contains(@class,"ecom-g-select-selector")]
```

### 多条件组合

```xpath
//div[@data-btm="c74711" and @style="display: block;"]
//input[@type="checkbox" and @class="auxo-checkbox-input"]
//label[contains(@class,"ecom-g-radio-wrapper") and contains(.,"下架")]
```

## 2. 输入框 input

HTML 示例：

```html
<input placeholder="请输入SPU" />
```

XPath：

```xpath
//input[@placeholder="请输入SPU"]
```

Selenium 输入：

```python
self.driver.find_element('//input[@placeholder="请输入SPU"]').send_keys(spu)
```

Selenium 清空后输入：

```python
ele = self.driver.find_element('//input[@placeholder="请输入SPU"]')
ele.send_keys(Keys.CONTROL + 'a')
ele.send_keys(spu)
```

如果使用项目里的 `safe_type`：

```python
self.driver.safe_type('//input[@placeholder="请输入SPU"]', spu)
```

TagUI 输入：

```python
r.type('//input[@placeholder="请输入SPU"]', spu)
```

TagUI 清空后输入：

```python
r.type('//input[@placeholder="请输入SPU"]', '[clear]' + spu)
```

项目中的常见写法：

```xpath
//div[@data-btm="c74711" and @style="display: block;"]//span[@class="ecom-g-sp-input"]/input
```

拆解：

```text
//div[@data-btm="c74711" and @style="display: block;"]
```

先定位当前显示的业务区域。

```text
//span[@class="ecom-g-sp-input"]
```

在业务区域内找输入框外层。

```text
/input
```

找这个 `span` 的直接子级 `input`。

## 3. 按钮 button

HTML 示例：

```html
<button>查询</button>
```

XPath：

```xpath
//button[.="查询"]
```

Selenium 点击：

```python
self.driver.safe_click('//button[.="查询"]')
```

TagUI 点击：

```python
r.click('//button[.="查询"]')
```

如果按钮文字可能带空格：

```xpath
//button[contains(.,"查询")]
```

如果页面上有多个查询按钮，建议加范围：

```xpath
//div[@data-btm="c74711" and @style="display: block;"]//button[.="查询"]
```

## 4. a 链接

HTML 示例：

```html
<a>发布商品</a>
```

XPath：

```xpath
//a[.="发布商品"]
```

Selenium：

```python
self.driver.safe_click('//a[.="发布商品"]')
```

TagUI：

```python
r.click('//a[.="发布商品"]')
```

表格第一行里的链接：

```xpath
//tbody[@class="ecom-g-table-tbody"]/tr[1]//a[.="发布商品"]
```

根据 SPU 找对应行，再点击这一行里的发布商品：

```xpath
//tbody//td[contains(.,"SPU值")]/parent::tr//a[.="发布商品"]
```

Python 拼接：

```python
self.driver.safe_click(f'//tbody//td[contains(.,"{spu}")]/parent::tr//a[.="发布商品"]')
```

## 5. div/span 伪按钮

很多前端页面不是标准 `button`，而是用 `div` 或 `span` 做点击区域。

HTML 示例：

```html
<span>发布商品</span>
```

XPath：

```xpath
//span[.="发布商品"]
```

点击：

```python
self.driver.safe_click('//span[.="发布商品"]')
```

如果真正可点击的是父级：

```xpath
//span[.="发布商品"]/parent::a
//span[.="发布商品"]/parent::button
//span[.="发布商品"]/parent::*
```

## 6. 下拉框

多数现代前端下拉框不是原生 `select`，而是 `div` 模拟。

HTML 示例：

```html
<div class="ecom-g-select-selector">请选择</div>
```

### 点击下拉框

```xpath
//div[@attr-field-id="运费模板"]//div[contains(@class,"ecom-g-select-selector")]
```

Selenium：

```python
self.driver.safe_click('//div[@attr-field-id="运费模板"]//div[contains(@class,"ecom-g-select-selector")]')
time.sleep(1)
```

TagUI：

```python
r.click('//div[@attr-field-id="运费模板"]//div[contains(@class,"ecom-g-select-selector")]')
r.wait(1)
```

### 选择下拉选项

如果选项有 `title`：

```xpath
//div[@title="满99元包邮"]
```

Selenium：

```python
self.driver.safe_click('//div[@title="满99元包邮"]')
```

TagUI：

```python
r.click('//div[@title="满99元包邮"]')
```

如果选项只有文字：

```xpath
//div[contains(@class,"rc-virtual-list")]//div[.="已上线"]
```

或者：

```xpath
//div[contains(@class,"rc-virtual-list")]//*[contains(.,"已上线")]
```

完整示例：

```python
self.driver.safe_click('//div[@attr-field-id="运费模板"]//div[contains(@class,"ecom-g-select-selector")]')
time.sleep(1)
self.driver.safe_click('//div[@title="满99元包邮"]')
```

## 7. 表格 table

HTML 示例：

```html
<tbody>
  <tr>
    <td>SPU123</td>
    <td>商品名称</td>
    <td><a>发布商品</a></td>
  </tr>
</tbody>
```

找所有表格行：

```xpath
//tbody/tr
```

找第一行：

```xpath
//tbody/tr[1]
```

找第一行第五列：

```xpath
//tbody/tr[1]/td[5]
```

找包含某个 SPU 的单元格：

```xpath
//tbody//td[contains(.,"SPU123")]
```

找包含某个 SPU 的整行：

```xpath
//tbody//td[contains(.,"SPU123")]/parent::tr
```

点击这一行里的发布商品：

```xpath
//tbody//td[contains(.,"SPU123")]/parent::tr//a[.="发布商品"]
```

Selenium：

```python
self.driver.safe_click(f'//tbody//td[contains(.,"{spu}")]/parent::tr//a[.="发布商品"]')
```

TagUI：

```python
r.click('//tbody//td[contains(.,"SPU123")]/parent::tr//a[.="发布商品"]')
```

读取第一行第一列：

```python
text = self.driver.find_element('//tbody/tr[1]/td[1]').text
```

TagUI：

```python
text = r.read('//tbody/tr[1]/td[1]')
```

## 8. checkbox 复选框

HTML 示例：

```html
<label>
  <input type="checkbox" />
  我已阅读
</label>
```

XPath：

```xpath
//input[@type="checkbox"]
```

根据文字找：

```xpath
//label[contains(.,"我已阅读")]//input[@type="checkbox"]
```

Selenium：

```python
self.driver.safe_click('//label[contains(.,"我已阅读")]//input[@type="checkbox"]')
```

如果 `input` 被隐藏，直接点 `label`：

```python
self.driver.safe_click('//label[contains(.,"我已阅读")]')
```

项目里类似写法：

```xpath
//input[@type="checkbox" and @class="auxo-checkbox-input"]
```

## 9. radio 单选框

HTML 示例：

```html
<label>
  <input type="radio" />
  下架
</label>
```

XPath：

```xpath
//label[contains(.,"下架")]//input[@type="radio"]
```

如果 `input` 不好点，点外层 `label`：

```xpath
//label[contains(.,"下架")]
```

项目中类似：

```xpath
//label[contains(@class,"ecom-g-radio-wrapper") and contains(.,"下架")]//input
```

## 10. 文件上传

HTML 示例：

```html
<input type="file" />
```

XPath：

```xpath
//input[@type="file"]
```

Selenium 上传本地文件：

```python
upload_input = self.browser.find_element(By.XPATH, '//input[@type="file"]')
upload_input.send_keys(r'F:\py\mispy-rpa\images\test.jpg')
```

项目中主图上传类似：

```python
upload_input = self.browser.find_element(
    By.XPATH,
    '//div[@attr-field-id="主图"]//div[contains(@class,"material-upload-button")][1]//input'
)
upload_input.send_keys(location_image)
```

注意：上传文件通常不是 `click`，而是找到 `input[type=file]` 后 `send_keys(文件路径)`。

## 11. 弹窗 modal

找弹窗：

```xpath
//div[contains(@class,"modal")]
```

找弹窗关闭按钮：

```xpath
//div[contains(@class,"modal")]//button[contains(@class,"close")]
```

项目里关闭弹窗：

```xpath
//div[@class="auxo-modal-content"]//button[@class="auxo-modal-close"]
```

Selenium：

```python
self.driver.safe_click('//div[@class="auxo-modal-content"]//button[@class="auxo-modal-close"]')
```

弹窗里的确定按钮：

```xpath
//div[contains(@class,"modal")]//button[.="确定"]
```

不要直接写：

```xpath
//button[.="确定"]
```

页面多个确定按钮时容易点错，最好加弹窗范围。

## 12. 图片 img

找所有图片：

```xpath
//img
```

按图片地址查找：

```xpath
//img[contains(@src,"image")]
```

读取图片地址：

```python
src = self.driver.find_element('//img[contains(@src,"image")]').get_attribute('src')
```

## 13. 读取文本和属性

读取元素文本：

```python
text = self.driver.find_element('//tbody/tr[1]/td[1]').text
```

TagUI：

```python
text = r.read('//tbody/tr[1]/td[1]')
```

读取输入框 value：

```python
value = self.driver.find_element('//input[@name="price"]').get_attribute('value')
```

读取属性：

```python
src = self.driver.find_element('//img').get_attribute('src')
href = self.driver.find_element('//a[.="发布商品"]').get_attribute('href')
```

## 14. 判断元素是否存在

Selenium：

```python
if self.driver.wait_for_element('//div[contains(.,"商品提交成功")]', 30):
    print("成功")
else:
    print("失败")
```

TagUI：

```python
if r.present('//div[contains(.,"商品提交成功")]'):
    print("成功")
```

TagUI 也常见：

```python
if r.exist('//button[.="查询"]'):
    r.click('//button[.="查询"]')
```

## 15. JS 强制赋值

有些 React/Vue 页面，普通 `send_keys` 看起来输入成功，但页面内部状态没有更新，保存时仍认为没填。这时可以用 JS 赋值并触发事件。

```python
ele = self.browser.find_element(By.XPATH, '//input[@name="price"]')
self.browser.execute_script("""
arguments[0].value = arguments[1];
arguments[0].dispatchEvent(new Event('input', { bubbles: true }));
arguments[0].dispatchEvent(new Event('change', { bubbles: true }));
""", ele, price)
```

适用情况：

```text
普通 send_keys 输入了，但提交时页面仍提示未填写
```

## 16. 常用模板

输入框：

```xpath
//div[@attr-field-id="商品标题"]//input
```

按钮：

```xpath
//button[.="查询"]
```

文字包含：

```xpath
//*[contains(.,"商品提交成功")]
```

下拉框：

```xpath
//div[@attr-field-id="运费模板"]//div[contains(@class,"select-selector")]
```

下拉选项：

```xpath
//div[@title="满99元包邮"]
```

表格某行：

```xpath
//tbody//td[contains(.,"SPU值")]/parent::tr
```

表格某行按钮：

```xpath
//tbody//td[contains(.,"SPU值")]/parent::tr//a[.="发布商品"]
```

弹窗按钮：

```xpath
//div[contains(@class,"modal")]//button[.="确定"]
```

图片：

```xpath
//img[contains(@src,"xxx")]
```

上传：

```xpath
//input[@type="file"]
```

## 17. 推荐定位优先级

优先使用稳定业务属性：

```xpath
//div[@attr-field-id="商品标题"]//input
//div[@data-btm="c74711"]
```

其次使用 `id`、`name`、`placeholder`：

```xpath
//input[@id="username"]
//input[@name="phone"]
//input[@placeholder="请输入SPU"]
```

再使用按钮文字：

```xpath
//button[.="查询"]
//span[.="发布商品"]
```

再使用 class 包含：

```xpath
//div[contains(@class,"ecom-g-select-selector")]
```

尽量少用纯位置：

```xpath
(//input)[12]
//tbody/tr[1]/td[5]
```

纯位置页面一改版就容易失效，除非表格结构非常稳定。

## 18. 当前项目建议写法

尽量先限定大范围，再找具体元素：

```xpath
//div[@data-btm="c74711" and @style="display: block;"]//button[.="查询"]
```

比下面这种更稳：

```xpath
//button[.="查询"]
```

表格操作尽量先用数据定位行，再点行内按钮：

```xpath
//tbody//td[contains(.,"SPU值")]/parent::tr//a[.="发布商品"]
```

比下面这种更稳：

```xpath
//tbody/tr[1]//a[.="发布商品"]
```

