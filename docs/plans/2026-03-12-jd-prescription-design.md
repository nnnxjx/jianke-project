# JD Prescription Download & Upload Design

## Module: `src/jd_prescription/`

### Files
- `main.py` - Entry point: login, download, upload
- `config.json` - Account & path config
- `__init__.py`

### Config Structure
```json
{
    "download_folder": "C:/Users/taohe/Downloads/处方图片",
    "csv_folder": "C:/Users/taohe/Downloads",
    "accounts": [
        { "shopName": "店铺名", "username": "账号", "password": "密码" }
    ]
}
```

### Flow
1. Per-account loop, each with isolated Chrome profile `jd_prescription_{username}`
2. Navigate to `https://rx.shop.jd.com/rx/rxInfo_list.action`
3. Check login state; if needed, login via `https://passport.shop.jd.com/login/index.action`
4. Set `startAuditDate` / `endAuditDate` = yesterday, submit query
5. Click "批量下载处方" → images to `download_folder`
6. Click "批量导出" → CSV to `csv_folder` (dynamic filename like `20260312185442.csv`)
7. Read CSV (GBK), build mapping: 订单号 → 处方单号
8. Iterate images, filename format: `{订单号}-0.jpg`
9. Upload each image to OSS: `POST http://service-gateway.internal.jianke.com/uploader/upload?module=vendor&name=oss2`
10. Assemble: `{ thirdOrderCode, prescriptionNumber, prescriptionFile: ossUrl }`
11. Batch (1000) call `service.presriptionReport()`
12. No file cleanup after upload
13. On failure: trigger WeChat webhook via `rpawxwebhook()`

### service.py Addition
```python
def uploadImage(file_path):
    with open(file_path, 'rb') as f:
        resp = requests.post(
            'http://service-gateway.internal.jianke.com/uploader/upload?module=vendor&name=oss2',
            files={'file': f}
        )
    return resp.json().get('url')
```

### Deployment
- Windows Task Scheduler, daily, entry: `python src/jd_prescription/main.py`
