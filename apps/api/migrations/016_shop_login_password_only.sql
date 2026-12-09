-- Migration 016: 密码统一由管理页面录入并加密存入数据库。
-- 015已发布，保持不变；该迁移移除旧的Nacos credentialRef指针列。
-- 执行前核对：SELECT COUNT(*) FROM shop_login_config WHERE credential_ref IS NOT NULL AND credential_ref <> '';
-- 非空引用必须先由管理员在店铺管理页录入同一密码并保存，完成后再执行本迁移。
-- 迁移执行器在非空引用时停止；此SQL仅用于已确认结果为0的数据库。
ALTER TABLE shop_login_config DROP COLUMN credential_ref;
