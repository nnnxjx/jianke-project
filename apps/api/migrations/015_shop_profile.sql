-- 店铺绑定、共享Profile和登录配置；无物理外键。旧任务默认LEGACY。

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

ALTER TABLE process ADD COLUMN routing_policy VARCHAR(32) NOT NULL COMMENT '流程路由策略，LEGACY兼容旧入口' DEFAULT 'LEGACY';

ALTER TABLE process ADD COLUMN routing_config_json JSON COMMENT '流程路由配置，不含凭据';

ALTER TABLE process ADD COLUMN routing_revision BIGINT NOT NULL COMMENT '流程路由配置修订号' DEFAULT '1';

ALTER TABLE task_plan ADD COLUMN origin_type VARCHAR(128) COMMENT '本次绑定的上游店铺标识';

ALTER TABLE task_plan ADD COLUMN profile_id VARCHAR(26) COMMENT '店铺共享Profile资源主键';

ALTER TABLE task_plan ADD COLUMN routing_policy VARCHAR(32) NOT NULL COMMENT '创建时固定的路由策略' DEFAULT 'LEGACY';

ALTER TABLE task_plan ADD COLUMN shop_binding_id VARCHAR(26) COMMENT '店铺Agent绑定主键';

ALTER TABLE task_plan ADD COLUMN binding_revision BIGINT COMMENT '绑定代次快照';

ALTER TABLE task_plan ADD COLUMN routing_snapshot_json JSON COMMENT '店铺路由快照，不含凭据';

ALTER TABLE task_plan ADD KEY ix_task_plan_shop_binding (shop_binding_id);

ALTER TABLE task_execution ADD COLUMN origin_type VARCHAR(128) COMMENT '本次绑定的上游店铺标识';

ALTER TABLE task_execution ADD COLUMN profile_id VARCHAR(26) COMMENT '店铺共享Profile资源主键';

ALTER TABLE task_execution ADD COLUMN routing_policy VARCHAR(32) NOT NULL COMMENT '创建时固定的路由策略' DEFAULT 'LEGACY';

ALTER TABLE task_execution ADD COLUMN shop_binding_id VARCHAR(26) COMMENT '店铺Agent绑定主键';

ALTER TABLE task_execution ADD COLUMN binding_revision BIGINT COMMENT '绑定代次快照';

ALTER TABLE task_execution ADD COLUMN routing_snapshot_json JSON COMMENT '店铺路由快照，不含凭据';

ALTER TABLE task_execution ADD COLUMN profile_generation BIGINT COMMENT '本次执行Profile代次';

ALTER TABLE task_execution ADD COLUMN browser_snapshot_json JSON COMMENT '本次执行浏览器快照，历史为空时兼容读取计划';

ALTER TABLE task_execution ADD KEY ix_task_execution_shop_binding (shop_binding_id);
