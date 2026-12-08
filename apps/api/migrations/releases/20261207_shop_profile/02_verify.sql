-- 015只读核对：全部status必须为PASS，否则不要发布新服务。
-- 字段/索引存在性、COMMENT、表引擎/排序规则检查；不读取账号密码。
-- 不替代对既有同名列的完整SHOW CREATE TABLE核对。
SELECT CONCAT('TABLE:', e.table_name) AS object_name,
       IF(t.TABLE_NAME IS NOT NULL AND t.ENGINE = 'InnoDB' AND t.TABLE_COLLATION = 'utf8mb4_unicode_ci', 'PASS', 'FAIL') AS status
FROM (
  SELECT 'shop_agent_binding' AS table_name
  UNION ALL
  SELECT 'shop_browser_profile' AS table_name
  UNION ALL
  SELECT 'shop_login_config' AS table_name
) e LEFT JOIN information_schema.TABLES t
 ON t.TABLE_SCHEMA = DATABASE() AND t.TABLE_NAME = e.table_name
ORDER BY object_name;

SELECT CONCAT('COLUMN:',e.table_name,'.',e.column_name) AS object_name,
       IF(c.COLUMN_NAME IS NOT NULL AND c.COLUMN_COMMENT <> '', 'PASS', 'FAIL') AS status
FROM (
  SELECT 'shop_agent_binding' AS table_name, 'id' AS column_name
  UNION ALL
  SELECT 'shop_agent_binding' AS table_name, 'origin_type' AS column_name
  UNION ALL
  SELECT 'shop_agent_binding' AS table_name, 'origin_type_hash' AS column_name
  UNION ALL
  SELECT 'shop_agent_binding' AS table_name, 'created_by' AS column_name
  UNION ALL
  SELECT 'shop_agent_binding' AS table_name, 'updated_by' AS column_name
  UNION ALL
  SELECT 'shop_agent_binding' AS table_name, 'created_at' AS column_name
  UNION ALL
  SELECT 'shop_agent_binding' AS table_name, 'updated_at' AS column_name
  UNION ALL
  SELECT 'shop_agent_binding' AS table_name, 'agent_id' AS column_name
  UNION ALL
  SELECT 'shop_agent_binding' AS table_name, 'status' AS column_name
  UNION ALL
  SELECT 'shop_agent_binding' AS table_name, 'revision' AS column_name
  UNION ALL
  SELECT 'shop_agent_binding' AS table_name, 'migration_id' AS column_name
  UNION ALL
  SELECT 'shop_agent_binding' AS table_name, 'migration_target_agent_id' AS column_name
  UNION ALL
  SELECT 'shop_agent_binding' AS table_name, 'migration_started_at' AS column_name
  UNION ALL
  SELECT 'shop_browser_profile' AS table_name, 'id' AS column_name
  UNION ALL
  SELECT 'shop_browser_profile' AS table_name, 'origin_type' AS column_name
  UNION ALL
  SELECT 'shop_browser_profile' AS table_name, 'origin_type_hash' AS column_name
  UNION ALL
  SELECT 'shop_browser_profile' AS table_name, 'created_by' AS column_name
  UNION ALL
  SELECT 'shop_browser_profile' AS table_name, 'updated_by' AS column_name
  UNION ALL
  SELECT 'shop_browser_profile' AS table_name, 'created_at' AS column_name
  UNION ALL
  SELECT 'shop_browser_profile' AS table_name, 'updated_at' AS column_name
  UNION ALL
  SELECT 'shop_browser_profile' AS table_name, 'browser_type' AS column_name
  UNION ALL
  SELECT 'shop_browser_profile' AS table_name, 'generation' AS column_name
  UNION ALL
  SELECT 'shop_browser_profile' AS table_name, 'environment_revision' AS column_name
  UNION ALL
  SELECT 'shop_browser_profile' AS table_name, 'status' AS column_name
  UNION ALL
  SELECT 'shop_login_config' AS table_name, 'id' AS column_name
  UNION ALL
  SELECT 'shop_login_config' AS table_name, 'origin_type' AS column_name
  UNION ALL
  SELECT 'shop_login_config' AS table_name, 'origin_type_hash' AS column_name
  UNION ALL
  SELECT 'shop_login_config' AS table_name, 'created_by' AS column_name
  UNION ALL
  SELECT 'shop_login_config' AS table_name, 'updated_by' AS column_name
  UNION ALL
  SELECT 'shop_login_config' AS table_name, 'created_at' AS column_name
  UNION ALL
  SELECT 'shop_login_config' AS table_name, 'updated_at' AS column_name
  UNION ALL
  SELECT 'shop_login_config' AS table_name, 'login_method' AS column_name
  UNION ALL
  SELECT 'shop_login_config' AS table_name, 'login_account' AS column_name
  UNION ALL
  SELECT 'shop_login_config' AS table_name, 'credential_ref' AS column_name
  UNION ALL
  SELECT 'shop_login_config' AS table_name, 'password_ciphertext' AS column_name
  UNION ALL
  SELECT 'shop_login_config' AS table_name, 'login_phone' AS column_name
  UNION ALL
  SELECT 'shop_login_config' AS table_name, 'otp_channel_id' AS column_name
  UNION ALL
  SELECT 'shop_login_config' AS table_name, 'revision' AS column_name
  UNION ALL
  SELECT 'process' AS table_name, 'routing_policy' AS column_name
  UNION ALL
  SELECT 'process' AS table_name, 'routing_config_json' AS column_name
  UNION ALL
  SELECT 'process' AS table_name, 'routing_revision' AS column_name
  UNION ALL
  SELECT 'task_plan' AS table_name, 'origin_type' AS column_name
  UNION ALL
  SELECT 'task_plan' AS table_name, 'profile_id' AS column_name
  UNION ALL
  SELECT 'task_plan' AS table_name, 'routing_policy' AS column_name
  UNION ALL
  SELECT 'task_plan' AS table_name, 'shop_binding_id' AS column_name
  UNION ALL
  SELECT 'task_plan' AS table_name, 'binding_revision' AS column_name
  UNION ALL
  SELECT 'task_plan' AS table_name, 'routing_snapshot_json' AS column_name
  UNION ALL
  SELECT 'task_execution' AS table_name, 'origin_type' AS column_name
  UNION ALL
  SELECT 'task_execution' AS table_name, 'profile_id' AS column_name
  UNION ALL
  SELECT 'task_execution' AS table_name, 'routing_policy' AS column_name
  UNION ALL
  SELECT 'task_execution' AS table_name, 'shop_binding_id' AS column_name
  UNION ALL
  SELECT 'task_execution' AS table_name, 'binding_revision' AS column_name
  UNION ALL
  SELECT 'task_execution' AS table_name, 'routing_snapshot_json' AS column_name
  UNION ALL
  SELECT 'task_execution' AS table_name, 'profile_generation' AS column_name
  UNION ALL
  SELECT 'task_execution' AS table_name, 'browser_snapshot_json' AS column_name
) e LEFT JOIN information_schema.COLUMNS c
 ON c.TABLE_SCHEMA = DATABASE() AND c.TABLE_NAME = e.table_name AND c.COLUMN_NAME = e.column_name
ORDER BY object_name;

SELECT CONCAT('INDEX:', e.table_name, '.', e.index_name) AS object_name,
       IF(i.column_names = e.column_names AND i.non_unique = e.non_unique, 'PASS', 'FAIL') AS status
FROM (
  SELECT 'task_plan' AS table_name, 'ix_task_plan_shop_binding' AS index_name, 'shop_binding_id' AS column_names, '1' AS non_unique
  UNION ALL
  SELECT 'task_execution' AS table_name, 'ix_task_execution_shop_binding' AS index_name, 'shop_binding_id' AS column_names, '1' AS non_unique
  UNION ALL
  SELECT 'shop_agent_binding' AS table_name, 'uk_shop_binding_origin_hash' AS index_name, 'origin_type_hash' AS column_names, '0' AS non_unique
  UNION ALL
  SELECT 'shop_agent_binding' AS table_name, 'ix_shop_binding_agent_status' AS index_name, 'agent_id,status' AS column_names, '1' AS non_unique
  UNION ALL
  SELECT 'shop_browser_profile' AS table_name, 'uk_shop_profile_origin_hash' AS index_name, 'origin_type_hash' AS column_names, '0' AS non_unique
  UNION ALL
  SELECT 'shop_login_config' AS table_name, 'uk_shop_login_origin_hash' AS index_name, 'origin_type_hash' AS column_names, '0' AS non_unique
) e LEFT JOIN (
  SELECT TABLE_NAME, INDEX_NAME, GROUP_CONCAT(COLUMN_NAME ORDER BY SEQ_IN_INDEX SEPARATOR ',') AS column_names,
         MIN(NON_UNIQUE) AS non_unique
  FROM information_schema.STATISTICS WHERE TABLE_SCHEMA = DATABASE()
  GROUP BY TABLE_NAME, INDEX_NAME
) i ON i.TABLE_NAME = e.table_name AND i.INDEX_NAME = e.index_name
ORDER BY object_name;
