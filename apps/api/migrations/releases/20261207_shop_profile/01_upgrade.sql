-- 店铺固定Agent / 共享Profile / 登录配置增量迁移（015手工执行版）
-- 来源：apps/api/migrations/015_shop_profile.sql；历史迁移文件保持不变。
-- 适用：已有RPA平台库（历史012～014须按README检查），MySQL 8.0+ / MariaDB 10.2+。
-- 在目标库同一连接中整体执行；客户端遇错停止，不使用 --force。
-- 已有列/索引按名称跳过，不自动纠正同名对象的结构差异。
-- 不新增本地店铺主数据，不迁移Cookie/浏览器目录，不写业务配置或密码。
-- 旧流程/计划/执行保留LEGACY默认值，不回填originType及历史快照。
-- MySQL DDL隐式提交，执行前暂停写入及调度并完成数据库备份。
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
SET time_zone = '+00:00';

CREATE TABLE IF NOT EXISTS shop_agent_binding (
	id VARCHAR(26) NOT NULL COMMENT '资源主键，应用生成ULID',
	origin_type VARCHAR(128) NOT NULL COMMENT '上游店铺唯一标识，保留原始字符串',
	origin_type_hash CHAR(64) NOT NULL COMMENT '店铺唯一标识SHA256哈希',
	created_by VARCHAR(128) NOT NULL COMMENT '创建用户名快照',
	updated_by VARCHAR(128) NOT NULL COMMENT '最近修改用户名快照',
	created_at DATETIME(6) NOT NULL COMMENT '创建时间UTC',
	updated_at DATETIME(6) NOT NULL COMMENT '最近修改时间UTC',
	agent_id VARCHAR(26) NOT NULL COMMENT '固定执行Agent主键，无物理外键',
	status VARCHAR(16) NOT NULL COMMENT '绑定状态ACTIVE或MIGRATING' DEFAULT 'ACTIVE',
	revision BIGINT NOT NULL COMMENT '绑定代次，迁移成功后递增' DEFAULT '1',
	migration_id VARCHAR(26) COMMENT '最近迁移操作ULID',
	migration_target_agent_id VARCHAR(26) COMMENT '迁移目标Agent，完成前不替换当前机器',
	migration_started_at DATETIME(6) COMMENT '当前迁移开始时间UTC',
	PRIMARY KEY (id),
	KEY ix_shop_binding_agent_status (agent_id, status),
	UNIQUE KEY uk_shop_binding_origin_hash (origin_type_hash)
)CHARSET=utf8mb4 ENGINE=InnoDB COMMENT='跨流程共享的店铺固定Agent绑定' COLLATE utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS shop_browser_profile (
	id VARCHAR(26) NOT NULL COMMENT '资源主键，应用生成ULID',
	origin_type VARCHAR(128) NOT NULL COMMENT '上游店铺唯一标识，保留原始字符串',
	origin_type_hash CHAR(64) NOT NULL COMMENT '店铺唯一标识SHA256哈希',
	created_by VARCHAR(128) NOT NULL COMMENT '创建用户名快照',
	updated_by VARCHAR(128) NOT NULL COMMENT '最近修改用户名快照',
	created_at DATETIME(6) NOT NULL COMMENT '创建时间UTC',
	updated_at DATETIME(6) NOT NULL COMMENT '最近修改时间UTC',
	browser_type VARCHAR(32) NOT NULL COMMENT '共享浏览器类型chrome或sincerely',
	generation BIGINT NOT NULL COMMENT 'Profile重建代次' DEFAULT '1',
	environment_revision BIGINT NOT NULL COMMENT '本机运行用户环境代次' DEFAULT '1',
	status VARCHAR(16) NOT NULL COMMENT 'Profile资源状态READY或MAINTENANCE，不承诺登录有效' DEFAULT 'READY',
	PRIMARY KEY (id),
	UNIQUE KEY uk_shop_profile_origin_hash (origin_type_hash)
)CHARSET=utf8mb4 ENGINE=InnoDB COMMENT='店铺共享浏览器Profile资源，不保存Cookie' COLLATE utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS shop_login_config (
	id VARCHAR(26) NOT NULL COMMENT '资源主键，应用生成ULID',
	origin_type VARCHAR(128) NOT NULL COMMENT '上游店铺唯一标识，保留原始字符串',
	origin_type_hash CHAR(64) NOT NULL COMMENT '店铺唯一标识SHA256哈希',
	created_by VARCHAR(128) NOT NULL COMMENT '创建用户名快照',
	updated_by VARCHAR(128) NOT NULL COMMENT '最近修改用户名快照',
	created_at DATETIME(6) NOT NULL COMMENT '创建时间UTC',
	updated_at DATETIME(6) NOT NULL COMMENT '最近修改时间UTC',
	login_method VARCHAR(32) NOT NULL COMMENT '默认登录方式',
	login_account VARCHAR(256) NOT NULL COMMENT '默认登录账号' DEFAULT '',
	credential_ref VARCHAR(256) COMMENT '受控凭据引用，不存明文密码',
	password_ciphertext TEXT COMMENT '由Nacos密钥加密的登录密码，不回显不写执行快照',
	login_phone VARCHAR(32) NOT NULL COMMENT '默认登录手机号' DEFAULT '',
	otp_channel_id VARCHAR(64) COMMENT '短信OTP通道标识，与业务渠道编码不同',
	revision BIGINT NOT NULL COMMENT '登录配置修订号' DEFAULT '1',
	PRIMARY KEY (id),
	UNIQUE KEY uk_shop_login_origin_hash (origin_type_hash)
)CHARSET=utf8mb4 ENGINE=InnoDB COMMENT='店铺RPA默认登录配置及凭据引用' COLLATE utf8mb4_unicode_ci;

-- shop_login_config.password_ciphertext：仅缺失时添加。
SET @rpa_shop_ddl = IF(
  EXISTS(SELECT 1 FROM information_schema.COLUMNS
         WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'shop_login_config' AND COLUMN_NAME = 'password_ciphertext'),
  'DO 0',
  'ALTER TABLE shop_login_config ADD COLUMN password_ciphertext TEXT COMMENT ''由Nacos密钥加密的登录密码，不回显不写执行快照'''
);
PREPARE rpa_shop_stmt FROM @rpa_shop_ddl;
EXECUTE rpa_shop_stmt;
DEALLOCATE PREPARE rpa_shop_stmt;

-- process.routing_policy：仅缺失时添加。
SET @rpa_shop_ddl = IF(
  EXISTS(SELECT 1 FROM information_schema.COLUMNS
         WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'process' AND COLUMN_NAME = 'routing_policy'),
  'DO 0',
  'ALTER TABLE process ADD COLUMN routing_policy VARCHAR(32) NOT NULL COMMENT ''流程路由策略，LEGACY兼容旧入口'' DEFAULT ''LEGACY'''
);
PREPARE rpa_shop_stmt FROM @rpa_shop_ddl;
EXECUTE rpa_shop_stmt;
DEALLOCATE PREPARE rpa_shop_stmt;

-- process.routing_config_json：仅缺失时添加。
SET @rpa_shop_ddl = IF(
  EXISTS(SELECT 1 FROM information_schema.COLUMNS
         WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'process' AND COLUMN_NAME = 'routing_config_json'),
  'DO 0',
  'ALTER TABLE process ADD COLUMN routing_config_json JSON COMMENT ''流程路由配置，不含凭据'''
);
PREPARE rpa_shop_stmt FROM @rpa_shop_ddl;
EXECUTE rpa_shop_stmt;
DEALLOCATE PREPARE rpa_shop_stmt;

-- process.routing_revision：仅缺失时添加。
SET @rpa_shop_ddl = IF(
  EXISTS(SELECT 1 FROM information_schema.COLUMNS
         WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'process' AND COLUMN_NAME = 'routing_revision'),
  'DO 0',
  'ALTER TABLE process ADD COLUMN routing_revision BIGINT NOT NULL COMMENT ''流程路由配置修订号'' DEFAULT ''1'''
);
PREPARE rpa_shop_stmt FROM @rpa_shop_ddl;
EXECUTE rpa_shop_stmt;
DEALLOCATE PREPARE rpa_shop_stmt;

-- task_plan.origin_type：仅缺失时添加。
SET @rpa_shop_ddl = IF(
  EXISTS(SELECT 1 FROM information_schema.COLUMNS
         WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'task_plan' AND COLUMN_NAME = 'origin_type'),
  'DO 0',
  'ALTER TABLE task_plan ADD COLUMN origin_type VARCHAR(128) COMMENT ''本次绑定的上游店铺标识'''
);
PREPARE rpa_shop_stmt FROM @rpa_shop_ddl;
EXECUTE rpa_shop_stmt;
DEALLOCATE PREPARE rpa_shop_stmt;

-- task_plan.profile_id：仅缺失时添加。
SET @rpa_shop_ddl = IF(
  EXISTS(SELECT 1 FROM information_schema.COLUMNS
         WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'task_plan' AND COLUMN_NAME = 'profile_id'),
  'DO 0',
  'ALTER TABLE task_plan ADD COLUMN profile_id VARCHAR(26) COMMENT ''店铺共享Profile资源主键'''
);
PREPARE rpa_shop_stmt FROM @rpa_shop_ddl;
EXECUTE rpa_shop_stmt;
DEALLOCATE PREPARE rpa_shop_stmt;

-- task_plan.routing_policy：仅缺失时添加。
SET @rpa_shop_ddl = IF(
  EXISTS(SELECT 1 FROM information_schema.COLUMNS
         WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'task_plan' AND COLUMN_NAME = 'routing_policy'),
  'DO 0',
  'ALTER TABLE task_plan ADD COLUMN routing_policy VARCHAR(32) NOT NULL COMMENT ''创建时固定的路由策略'' DEFAULT ''LEGACY'''
);
PREPARE rpa_shop_stmt FROM @rpa_shop_ddl;
EXECUTE rpa_shop_stmt;
DEALLOCATE PREPARE rpa_shop_stmt;

-- task_plan.shop_binding_id：仅缺失时添加。
SET @rpa_shop_ddl = IF(
  EXISTS(SELECT 1 FROM information_schema.COLUMNS
         WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'task_plan' AND COLUMN_NAME = 'shop_binding_id'),
  'DO 0',
  'ALTER TABLE task_plan ADD COLUMN shop_binding_id VARCHAR(26) COMMENT ''店铺Agent绑定主键'''
);
PREPARE rpa_shop_stmt FROM @rpa_shop_ddl;
EXECUTE rpa_shop_stmt;
DEALLOCATE PREPARE rpa_shop_stmt;

-- task_plan.binding_revision：仅缺失时添加。
SET @rpa_shop_ddl = IF(
  EXISTS(SELECT 1 FROM information_schema.COLUMNS
         WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'task_plan' AND COLUMN_NAME = 'binding_revision'),
  'DO 0',
  'ALTER TABLE task_plan ADD COLUMN binding_revision BIGINT COMMENT ''绑定代次快照'''
);
PREPARE rpa_shop_stmt FROM @rpa_shop_ddl;
EXECUTE rpa_shop_stmt;
DEALLOCATE PREPARE rpa_shop_stmt;

-- task_plan.routing_snapshot_json：仅缺失时添加。
SET @rpa_shop_ddl = IF(
  EXISTS(SELECT 1 FROM information_schema.COLUMNS
         WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'task_plan' AND COLUMN_NAME = 'routing_snapshot_json'),
  'DO 0',
  'ALTER TABLE task_plan ADD COLUMN routing_snapshot_json JSON COMMENT ''店铺路由快照，不含凭据'''
);
PREPARE rpa_shop_stmt FROM @rpa_shop_ddl;
EXECUTE rpa_shop_stmt;
DEALLOCATE PREPARE rpa_shop_stmt;

-- task_plan.ix_task_plan_shop_binding：仅缺失时添加。
SET @rpa_shop_ddl = IF(
  EXISTS(SELECT 1 FROM information_schema.STATISTICS
         WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'task_plan' AND INDEX_NAME = 'ix_task_plan_shop_binding'),
  'DO 0',
  'ALTER TABLE task_plan ADD KEY ix_task_plan_shop_binding (shop_binding_id)'
);
PREPARE rpa_shop_stmt FROM @rpa_shop_ddl;
EXECUTE rpa_shop_stmt;
DEALLOCATE PREPARE rpa_shop_stmt;

-- task_execution.origin_type：仅缺失时添加。
SET @rpa_shop_ddl = IF(
  EXISTS(SELECT 1 FROM information_schema.COLUMNS
         WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'task_execution' AND COLUMN_NAME = 'origin_type'),
  'DO 0',
  'ALTER TABLE task_execution ADD COLUMN origin_type VARCHAR(128) COMMENT ''本次绑定的上游店铺标识'''
);
PREPARE rpa_shop_stmt FROM @rpa_shop_ddl;
EXECUTE rpa_shop_stmt;
DEALLOCATE PREPARE rpa_shop_stmt;

-- task_execution.profile_id：仅缺失时添加。
SET @rpa_shop_ddl = IF(
  EXISTS(SELECT 1 FROM information_schema.COLUMNS
         WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'task_execution' AND COLUMN_NAME = 'profile_id'),
  'DO 0',
  'ALTER TABLE task_execution ADD COLUMN profile_id VARCHAR(26) COMMENT ''店铺共享Profile资源主键'''
);
PREPARE rpa_shop_stmt FROM @rpa_shop_ddl;
EXECUTE rpa_shop_stmt;
DEALLOCATE PREPARE rpa_shop_stmt;

-- task_execution.routing_policy：仅缺失时添加。
SET @rpa_shop_ddl = IF(
  EXISTS(SELECT 1 FROM information_schema.COLUMNS
         WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'task_execution' AND COLUMN_NAME = 'routing_policy'),
  'DO 0',
  'ALTER TABLE task_execution ADD COLUMN routing_policy VARCHAR(32) NOT NULL COMMENT ''创建时固定的路由策略'' DEFAULT ''LEGACY'''
);
PREPARE rpa_shop_stmt FROM @rpa_shop_ddl;
EXECUTE rpa_shop_stmt;
DEALLOCATE PREPARE rpa_shop_stmt;

-- task_execution.shop_binding_id：仅缺失时添加。
SET @rpa_shop_ddl = IF(
  EXISTS(SELECT 1 FROM information_schema.COLUMNS
         WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'task_execution' AND COLUMN_NAME = 'shop_binding_id'),
  'DO 0',
  'ALTER TABLE task_execution ADD COLUMN shop_binding_id VARCHAR(26) COMMENT ''店铺Agent绑定主键'''
);
PREPARE rpa_shop_stmt FROM @rpa_shop_ddl;
EXECUTE rpa_shop_stmt;
DEALLOCATE PREPARE rpa_shop_stmt;

-- task_execution.binding_revision：仅缺失时添加。
SET @rpa_shop_ddl = IF(
  EXISTS(SELECT 1 FROM information_schema.COLUMNS
         WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'task_execution' AND COLUMN_NAME = 'binding_revision'),
  'DO 0',
  'ALTER TABLE task_execution ADD COLUMN binding_revision BIGINT COMMENT ''绑定代次快照'''
);
PREPARE rpa_shop_stmt FROM @rpa_shop_ddl;
EXECUTE rpa_shop_stmt;
DEALLOCATE PREPARE rpa_shop_stmt;

-- task_execution.routing_snapshot_json：仅缺失时添加。
SET @rpa_shop_ddl = IF(
  EXISTS(SELECT 1 FROM information_schema.COLUMNS
         WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'task_execution' AND COLUMN_NAME = 'routing_snapshot_json'),
  'DO 0',
  'ALTER TABLE task_execution ADD COLUMN routing_snapshot_json JSON COMMENT ''店铺路由快照，不含凭据'''
);
PREPARE rpa_shop_stmt FROM @rpa_shop_ddl;
EXECUTE rpa_shop_stmt;
DEALLOCATE PREPARE rpa_shop_stmt;

-- task_execution.profile_generation：仅缺失时添加。
SET @rpa_shop_ddl = IF(
  EXISTS(SELECT 1 FROM information_schema.COLUMNS
         WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'task_execution' AND COLUMN_NAME = 'profile_generation'),
  'DO 0',
  'ALTER TABLE task_execution ADD COLUMN profile_generation BIGINT COMMENT ''本次执行Profile代次'''
);
PREPARE rpa_shop_stmt FROM @rpa_shop_ddl;
EXECUTE rpa_shop_stmt;
DEALLOCATE PREPARE rpa_shop_stmt;

-- task_execution.browser_snapshot_json：仅缺失时添加。
SET @rpa_shop_ddl = IF(
  EXISTS(SELECT 1 FROM information_schema.COLUMNS
         WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'task_execution' AND COLUMN_NAME = 'browser_snapshot_json'),
  'DO 0',
  'ALTER TABLE task_execution ADD COLUMN browser_snapshot_json JSON COMMENT ''本次执行浏览器快照，历史为空时兼容读取计划'''
);
PREPARE rpa_shop_stmt FROM @rpa_shop_ddl;
EXECUTE rpa_shop_stmt;
DEALLOCATE PREPARE rpa_shop_stmt;

-- task_execution.ix_task_execution_shop_binding：仅缺失时添加。
SET @rpa_shop_ddl = IF(
  EXISTS(SELECT 1 FROM information_schema.STATISTICS
         WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'task_execution' AND INDEX_NAME = 'ix_task_execution_shop_binding'),
  'DO 0',
  'ALTER TABLE task_execution ADD KEY ix_task_execution_shop_binding (shop_binding_id)'
);
PREPARE rpa_shop_stmt FROM @rpa_shop_ddl;
EXECUTE rpa_shop_stmt;
DEALLOCATE PREPARE rpa_shop_stmt;

SET @rpa_shop_ddl = NULL;
-- 执行结束后，在相同目标库运行02_verify.sql。
