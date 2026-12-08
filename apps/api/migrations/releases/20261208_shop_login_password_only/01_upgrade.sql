-- Migration 016: 店铺密码统一通过页面录入并加密存入数据库。
-- 015保持不可变；本脚本移除旧credential_ref列，Nacos只保留Fernet encryption_key。
-- 必须使用MySQL/MariaDB同一连接完整执行，遇到PREPARE错误立即停止。
-- 如历史引用非空，先在页面录入同一密码并保存，再重试；本脚本不会删除引用数据。
SET @shop_has_credential_ref = (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'shop_login_config' AND COLUMN_NAME = 'credential_ref'
);
SET @shop_credential_ref_count = 0;
SET @shop_count_sql = IF(
  @shop_has_credential_ref = 1,
  CONCAT('SELECT COUNT(*) INTO @shop_credential_ref_count FROM shop_login_config WHERE credential_ref IS NOT NULL AND credential_ref <> ', QUOTE('')),
  'SET @shop_credential_ref_count = 0'
);
PREPARE shop_credential_count_stmt FROM @shop_count_sql;
EXECUTE shop_credential_count_stmt;
DEALLOCATE PREPARE shop_credential_count_stmt;
SET @shop_drop_sql = CASE
  WHEN @shop_credential_ref_count > 0 THEN 'THIS MIGRATION IS BLOCKED: non-empty credential_ref rows must be migrated first'
  WHEN @shop_has_credential_ref = 1 THEN 'ALTER TABLE shop_login_config DROP COLUMN credential_ref'
  ELSE 'DO 0'
END;
PREPARE shop_credential_drop_stmt FROM @shop_drop_sql;
EXECUTE shop_credential_drop_stmt;
DEALLOCATE PREPARE shop_credential_drop_stmt;
