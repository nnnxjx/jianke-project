京东药品普通发品 Windows 运营版

1. 将商品 Excel 放在 jd-drug-sale-0.1.0.exe 同级，命名为 jd.xlsx。
2. 关闭正在打开的商品 Excel，双击 EXE。默认执行正式发品。
3. 首次运行会生成 input.json，可在其中修改 excelPath 等参数。
4. 第一次运行或登录失效时，在弹出的京东浏览器里手动登录，按页面提示完成验证。默认等待 10 分钟，登录成功后会继续处理。
5. 完成后查看 Excel 的「结果」列。运行结果也保存在 work/result.json。重跑某条商品前，只清空该行的「结果」。

电脑需要安装 Chrome 或 Sincerely Chromium，并能访问京东商家后台和公司内部的预检、规格归一化服务。浏览器登录态保存在本目录的 work/browser-profile 下。请确认手动登录的是本次发品的目标店铺。需要校验店铺名时，可在 input.json 中设置 shopName。
