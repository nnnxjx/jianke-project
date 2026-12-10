京东药品普通发品 Windows 运营版

1. 将商品 Excel 放在 jd-drug-sale-0.1.1.exe 同级，命名为 jd.xlsx。
2. 关闭正在打开的商品 Excel，双击 EXE。默认执行正式发品。
3. 首次运行会生成 input.json，可在其中修改 excelPath 等参数。
4. 登录缓存有效时流程直接继续。需要登录时，在弹出的京东浏览器里手动登录，按页面提示完成验证。默认等待 10 分钟。
5. 完成后查看 Excel 的「结果」列。运行结果也保存在 work/result.json。重跑某条商品前，只清空该行的「结果」。
6. 上次运行意外退出时，流程会自动清理该进程留下的工作目录锁。如果中断前刚提交上架，请先到京东后台核对结果，再决定是否重跑该商品。

电脑需要安装 Chrome 或 Sincerely Chromium，并能访问京东商家后台和公司内部的预检、规格归一化服务。Sincerely Chromium 使用 %LOCALAPPDATA%/Chromium/User Data。Chrome 优先使用 EXE 同级的 .rpa/browser-profile，已有旧版 EXE 时可将新版放在同一目录。该 Chrome 缓存尚未初始化时，会复用此前已初始化的 work/browser-profile。运行前关闭使用同一缓存目录的浏览器窗口。请确认登录的是本次发品的目标店铺。需要校验店铺名时，可在 input.json 中设置 shopName。
