# 京东药品普通发品

平台流程编码为 `jd-drug-sale`。先在药品标品库点击「建品」读取京东类目，随后在「普通发品」搜索叶子类目。只有搜索结果中一条完整类目路径与建品页一致，才进入编辑表单并上架。

## 输入

- 输入 `.xlsx`，第一个工作表的第一行是表头，每行一个商品。填写 `商品ID`、`批准文号`、`通用名`、`品牌`、`商品规格`，并填写至少一组 `规格`、`价格`、`库存`、`商家sku`。第二组起使用 `.1`、`.2` 后缀。`商品规格` 是标品规格，如 `20mg*6粒`，`规格` 是销售包装数量，如 `1`、`3`。
- 药品属性列为 `药品剂型`、`国产/进口`、`剂型`、`商品类别`、`药品分类`。京东带出的属性值会保留，京东表单需要补填时读取对应列。类目由流程读取，Excel 没有类目列也可以运行。
- 在发品表单选择标品时，按批准文号、商品规格及选填的 `生产厂家` 查询并核对。只有唯一一条标品匹配才继续填写 SKU。
- `结果` 留空才会处理，正式发品会回写结果。新版结构化结果中的 `categoryPath` 按顺序保留本次识别出的类目。
- 店铺、账号密码及短信配置沿用京东健康极致建品的约定。禁售和控价优先使用 Agent 的 `BANNED_CHANNEL_USERNAME`、`BANNED_CHANNEL_PASSWORD` 和 `PRICE_PRECHECK_AUTH`，未设置时沿用发布包内同步的京东健康预检配置。`PRICE_PRECHECK_AUTH` 格式为 `用户名:密码`。规格归一化沿用 `PRICE_PULSE_BASE_URL`。

## 本地校验和发布包

在本目录使用 Python 3.12.4 安装 `requirements.lock`。复制 `input.example.json` 并填写 Excel 路径后，可先用 `validate` 模式校验表格，流程不会启动浏览器。

```powershell
python -m pip install -r requirements.lock
python src/main.py --input input.json --output result.json
```

在仓库根目录生成并校验带预检默认配置的流程 ZIP，然后用该 ZIP 发布。

```powershell
python processes/jd_drug_sale/build_package.py --output target/jd-drug-sale-0.1.2.zip
python apps/process-cli/rpa-process.py validate target/jd-drug-sale-0.1.2.zip
```

## Windows 运营版单文件 EXE

在 Windows 上进入本流程目录，运行版本锁定的 PyInstaller。

```powershell
uv run --project . --with pyinstaller==6.19.0 python -m PyInstaller jd-drug-sale.spec --noconfirm --clean
```

产物为 `dist/jd-drug-sale-0.1.2.exe`。运营同事将商品表放到 EXE 同级并命名为 `jd.xlsx`，然后双击 EXE。首次运行会生成可修改的 `input.json`。浏览器启动后优先复用同类型的旧版极致建品登录缓存，未登录或登录态失效时在弹出的窗口手动登录。更多说明见 `operator/README.txt`。
