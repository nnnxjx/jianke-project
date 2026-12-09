# Migration 016 — 数据库统一保存店铺登录密码

`credential_ref` 是 015 早期方案的 Nacos 凭据引用列。当前统一由页面录入密码，API使用Nacos中的Fernet密钥加密后写入 `password_ciphertext`；Nacos不再存店铺 `values`。

## 变更

- 移除 `shop_login_config.credential_ref` 列与 `credentialRef` API字段。
- 保留 `shop_credentials.encryption_key`，用于页面密码的数据库加解密。
- API迁移器和手工SQL都会在非空引用数据时停止，不会静默丢弃引用。
- 历史 `015_shop_profile.sql` 及 2026-12-07发布包保持不变。

## 执行

1. 备份数据库并暂停应用写入。
2. 执行并确认返回0：

   ```sql
   SELECT COUNT(*) AS legacy_reference_count
   FROM shop_login_config
   WHERE credential_ref IS NOT NULL AND credential_ref <> '';
   ```

3. 若非0，在旧应用仍能解引用时，通过店铺管理页为对应店铺重新录入相同密码并保存；确认记录均为0。dev库在本次变更前核验为0。
4. 在同一MySQL/MariaDB连接完整执行 `01_upgrade.sql`；非空引用时PREPARE故意失败并中止。
5. 执行 `02_verify.sql`，两项均为PASS后发布新API。
6. 从Nacos `shop_credentials` 删除 `values`，保留 `encryption_key`；不在代码或仓库保存密钥。

应用启动迁移入口 `app.rpa_platform.shop_migration.upgrade(engine)` 会按相同规则执行016，并支持重复运行。数据库列删除属于DDL，须有备份；回退应恢复备份/版本，不重新引入密码引用旁路。

## dev 执行记录

2026-12-08在Nacos dev配置指向的 `rpa_platform` 执行016前，`credential_ref`非空行数为0、`shop_login_config`总行数为0。迁移后核对旧列不存在、`password_ciphertext`仍存在、行数保持0。Nacos `shop_credentials.values`已删除，`encryption_key`保留。API代码发布/重启需另行完成。
