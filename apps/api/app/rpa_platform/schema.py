from sqlalchemy import Boolean, CheckConstraint, Column, DateTime, Integer, BigInteger, Index, MetaData, String, Table, Text, JSON, UniqueConstraint, CHAR
from sqlalchemy.dialects.mysql import DATETIME

metadata = MetaData()

task_input_file = Table('task_input_file', metadata,
    Column('id', String(26), primary_key=True, comment='输入文件主键，应用生成的 ULID'),
    Column('process_version_id', String(26), nullable=False, comment='文件绑定的流程版本 ID'),
    Column('parameter_name', String(128), nullable=False, comment='对应的顶层参数名称'),
    Column('file_name', String(255), nullable=False, comment='上传文件名快照'),
    Column('object_key', String(500), nullable=False, comment='不可变 COS 对象路径'),
    Column('sha256', String(64), nullable=False, comment='文件 SHA-256 校验值'),
    Column('size_bytes', BigInteger, nullable=False, comment='文件字节数'),
    Column('content_type', String(128), nullable=False, comment='校验后的文件媒体类型'),
    Column('created_by', String(128), nullable=False, comment='上传用户名快照'),
    Column('created_at', DateTime, nullable=False, comment='上传时间 UTC'),
    Index('ix_task_input_file_process_version_id', 'process_version_id'),
)

process = Table("process", metadata,
    Column("id", String(26), primary_key=True, comment="流程主键"),
    Column("code", String(64), nullable=False, unique=True, comment="流程编码"),
    Column("name", String(128), nullable=False, comment="流程名称"),
    Column("description", String(1000), nullable=False, default="", comment="流程说明"),
    Column("owner", String(128), nullable=False, default="", comment="流程负责人"),
    Column("enabled", Boolean, nullable=False, default=True, comment="是否启用"),
    Column("created_at", DateTime, nullable=False, comment="创建时间 UTC"),
    Column("updated_at", DateTime, nullable=False, comment="更新时间 UTC"),
)

process_version = Table("process_version", metadata,
    Column("id", String(26), primary_key=True, comment="流程版本主键"),
    Column("process_id", String(26), nullable=False, comment="所属流程 ID"),
    Column("version", String(32), nullable=False, comment="版本号"),
    Column("published_sequence", BigInteger, nullable=False, comment="发布顺序"),
    Column("status", String(16), nullable=False, default="PUBLISHED", comment="PUBLISHED/RETIRED"),
    Column("artifact_key", String(500), nullable=False, comment="COS 对象路径"),
    Column("artifact_sha256", String(64), nullable=False, comment="制品哈希"),
    Column("artifact_size", BigInteger, nullable=False, comment="制品大小"),
    Column("manifest_json", JSON, nullable=False, comment="manifest 快照"),
    Column("parameter_schema_json", JSON, nullable=False, comment="参数 Schema"),
    Column("result_schema_json", JSON, nullable=True, comment="可选业务结果 Schema，仅 outputs.enabled 为 true 时使用"),
    Column("published_at", DateTime, nullable=False, comment="发布时间 UTC"),
    Column("retired_at", DateTime, nullable=True, comment="停用时间 UTC"),
    Column("created_by", String(128), nullable=False, comment="发布用户名快照"),
    UniqueConstraint("process_id", "version", name="uk_process_version"),
)

task_plan = Table("task_plan", metadata,
    Column("id", String(26), primary_key=True, comment="计划主键"),
    Column("process_id", String(26), nullable=False, comment="流程 ID"),
    Column("process_version_id", String(26), nullable=False, comment="固定版本 ID"),
    Column("agent_id", String(26), nullable=True, comment="待分配或固定 Agent ID"),
    Column("name", String(128), nullable=False, comment="计划名称"),
    Column("trigger_type", String(16), nullable=False, comment="IMMEDIATE/SCHEDULED/CRON"),
    Column("cron_expression", String(128), nullable=True, comment="Cron 表达式"),
    Column("scheduled_at", DateTime, nullable=True, comment="指定时间单次执行的原定时间 UTC"),
    Column("parameters_json", JSON, nullable=False, comment="参数快照"),
    Column("browser_json", JSON, nullable=False, comment="浏览器配置"),
    Column("enabled", Boolean, nullable=False, default=True, comment="是否启用"),
    Column("next_fire_at", DateTime, nullable=True, comment="下次触发时间 UTC"),
    Column("last_fire_at", DateTime, nullable=True, comment="上次触发时间 UTC"),
    Column("created_by", String(128), nullable=False, comment="创建用户名快照"),
    Column("created_at", DateTime, nullable=False, comment="创建时间 UTC"),
    Column("updated_at", DateTime, nullable=False, comment="更新时间 UTC"),
    CheckConstraint("(trigger_type = 'CRON' AND cron_expression IS NOT NULL AND scheduled_at IS NULL) OR (trigger_type = 'IMMEDIATE' AND cron_expression IS NULL AND scheduled_at IS NULL) OR (trigger_type = 'SCHEDULED' AND cron_expression IS NULL AND scheduled_at IS NOT NULL)", name="ck_plan_trigger_cron"),
)

task_execution = Table("task_execution", metadata,
    Column("id", String(26), primary_key=True, comment="执行主键"),
    Column("plan_id", String(26), nullable=True, comment="来源计划 ID"),
    Column("request_id", String(128), nullable=False, comment="幂等请求号"),
    Column("request_id_hash", String(64), nullable=False, comment="请求哈希"),
    Column("scheduled_fire_time", DateTime, nullable=True, comment="计划触发时间 UTC"),
    Column("process_version_id", String(26), nullable=False, comment="实际版本 ID"),
    Column("artifact_sha256", String(64), nullable=False, comment="执行制品哈希"),
    Column("agent_id", String(26), nullable=True, comment="执行 Agent ID"),
    Column("status", String(32), nullable=False, default="QUEUED", comment="执行状态：待分配、排队、运行中、成功、失败、取消"),
    Column("attempt", Integer, nullable=False, default=1, comment="尝试次数"),
    Column("lease_token_hash", String(64), nullable=True, comment="租约哈希"),
    Column("lease_generation", BigInteger, nullable=False, default=0, comment="租约 fencing 版本"),
    Column("lease_until", DateTime, nullable=True, comment="租约过期时间 UTC"),
    Column("exit_code", Integer, nullable=True, comment="进程退出码"),
    Column("error_code", String(64), nullable=True, comment="错误码"),
    Column("error_message", String(2000), nullable=True, comment="错误摘要"),
    Column("input_snapshot_json", JSON, nullable=False, comment="输入快照"),
    Column("output_snapshot_json", JSON, nullable=True, comment="可选业务结果快照，关闭采集时为空"),
    Column("cancel_requested_at", DateTime, nullable=True, comment="取消请求时间 UTC"),
    Column("started_at", DateTime, nullable=True, comment="开始时间 UTC"),
    Column("finished_at", DateTime, nullable=True, comment="完成时间 UTC"),
    Column("created_at", DateTime, nullable=False, comment="创建时间 UTC"),
    UniqueConstraint("request_id_hash", name="uk_execution_request_hash"),
    UniqueConstraint("plan_id", "scheduled_fire_time", name="uk_execution_schedule"),
)

execution_log = Table("execution_log", metadata,
    Column("execution_id", String(26), primary_key=True, comment="执行 ID"),
    Column("seq", BigInteger, primary_key=True, comment="执行内序号"),
    Column("event_id", String(64), nullable=True, comment="执行内稳定日志标识，旧日志可为空"),
    Column("payload_hash", String(64), nullable=True, comment="规范化日志内容 SHA-256，用于重传冲突校验"),
    Column("event_time", DateTime, nullable=False, comment="事件时间 UTC"),
    Column("log_source", String(16), nullable=False, default="PROCESS", comment="PLATFORM/PROCESS"),
    Column("level", String(16), nullable=False, comment="日志级别"),
    Column("event", String(128), nullable=False, comment="事件名称"),
    Column("message", Text, nullable=False, comment="日志消息，本期不新增脱敏处理"),
    Column("step", String(128), nullable=True, comment="业务步骤"),
    Column("fields_json", JSON, nullable=False, comment="结构化字段"),
    Column("ingested_at", DateTime, nullable=False, comment="接收时间 UTC"),
    CheckConstraint("log_source IN ('PLATFORM','PROCESS')", name="ck_execution_log_source"),
    UniqueConstraint("execution_id", "event_id", name="uk_execution_log_event"),
)

execution_artifact = Table("execution_artifact", metadata,
    Column("id", String(26), primary_key=True, comment="运行文件记录主键"),
    Column("execution_id", String(26), nullable=False, comment="所属执行 ID"),
    Column("type", String(32), nullable=False, comment="文件类型"),
    Column("file_name", String(255), nullable=False, comment="展示文件名"),
    Column("object_key", String(500), nullable=False, comment="COS 对象路径"),
    Column("object_key_hash", String(64), nullable=False, comment="对象路径哈希"),
    Column("sha256", String(64), nullable=False, comment="文件内容哈希"),
    Column("size_bytes", BigInteger, nullable=False, comment="文件大小"),
    Column("content_type", String(128), nullable=False, default="application/octet-stream", comment="文件 MIME 类型"),
    Column("created_at", DateTime, nullable=False, comment="登记时间 UTC"),
    UniqueConstraint("execution_id", "object_key_hash", name="uk_execution_artifact_object_hash"),
)

agent_device = Table("agent_device", metadata,
    Column("id", String(26), primary_key=True, comment="Agent 主键"),
    Column("name", String(128), nullable=False, comment="设备名称"),
    Column("fingerprint", String(256), nullable=False, comment="设备指纹"),
    Column("fingerprint_hash", String(64), nullable=True, unique=True, comment="指纹哈希"),
    Column("agent_version", String(64), nullable=False, default="", comment="Agent 版本"),
    Column("status", String(16), nullable=False, default="PENDING", comment="设备状态"),
    Column("receive_enabled", Boolean, nullable=False, default=True, comment="是否允许领取"),
    Column("os", String(32), nullable=False, default="windows", comment="操作系统"),
    Column("arch", String(32), nullable=False, default="x64", comment="架构"),
    Column("capabilities_json", JSON, nullable=False, comment="能力摘要"),
    Column("browsers_json", JSON, nullable=False, comment="浏览器能力"),
    Column("interactive_session", Boolean, nullable=False, default=False, comment="桌面会话"),
    Column("last_seen_at", DateTime, nullable=True, comment="最近心跳 UTC"),
    Column("token_hash", String(64), nullable=True, comment="Token 哈希"),
    Column("deleted_at", DateTime, nullable=True, comment="删除时间 UTC"),
    Column("created_at", DateTime, nullable=False, comment="创建时间 UTC"),
    Column("updated_at", DateTime, nullable=False, comment="更新时间 UTC"),
)

agent_bind_code = Table("agent_bind_code", metadata,
    Column("id", String(26), primary_key=True, comment="绑定码主键"),
    Column("code_hash", String(64), nullable=False, unique=True, comment="绑定码哈希"),
    Column("created_by", String(128), nullable=False, comment="创建用户名快照"),
    Column("created_at", DateTime, nullable=False, comment="创建时间 UTC"),
    Column("expires_at", DateTime, nullable=False, comment="过期时间 UTC"),
    Column("used_at", DateTime, nullable=True, comment="使用时间 UTC"),
    Column("used_agent_id", String(26), nullable=True, comment="使用 Agent ID"),
    Column("target_agent_id", String(26), nullable=True, comment="重新绑定目标机器人 ID"),
    Index("ix_agent_bind_code_target_agent", "target_agent_id"),
)

scheduler_lock = Table("scheduler_lock", metadata,
    Column("lock_name", String(64), primary_key=True, comment="锁名称"),
    Column("owner_id", String(128), nullable=False, comment="Pod 标识"),
    Column("lease_until", DateTime, nullable=False, comment="租约过期 UTC"),
    Column("updated_at", DateTime, nullable=False, comment="更新时间 UTC"),
)

audit_event = Table("audit_event", metadata,
    Column("id", String(26), primary_key=True, comment="审计主键"),
    Column("actor_type", String(32), nullable=False, comment="USER/AGENT/SYSTEM"),
    Column("actor_id", String(64), nullable=True, comment="操作者标识"),
    Column("action", String(128), nullable=False, comment="操作名称"),
    Column("resource_type", String(64), nullable=False, comment="资源类型"),
    Column("resource_id", String(26), nullable=True, comment="资源 ID"),
    Column("before_json", JSON, nullable=True, comment="变更前快照"),
    Column("after_json", JSON, nullable=True, comment="变更后快照"),
    Column("trace_id", String(64), nullable=True, comment="链路 ID"),
    Column("created_at", DateTime, nullable=False, comment="审计时间 UTC"),
)


# Shop resources are keyed by upstream originType; no local shop master is kept.
def _shop_columns():
    utc = DateTime().with_variant(DATETIME(fsp=6), "mysql", "mariadb")
    return [
        Column('id', String(26), primary_key=True, comment='资源主键，应用生成ULID'),
        Column('origin_type', String(128), nullable=False, comment='上游店铺唯一标识，保留原始字符串'),
        Column('origin_type_hash', CHAR(64), nullable=False, comment='店铺唯一标识SHA256哈希'),
        Column('created_by', String(128), nullable=False, comment='创建用户名快照'),
        Column('updated_by', String(128), nullable=False, comment='最近修改用户名快照'),
        Column('created_at', utc, nullable=False, comment='创建时间UTC'),
        Column('updated_at', utc, nullable=False, comment='最近修改时间UTC'),
    ]


_shop_options = {'mysql_charset': 'utf8mb4', 'mysql_collate': 'utf8mb4_unicode_ci', 'mysql_engine': 'InnoDB'}
shop_agent_binding = Table('shop_agent_binding', metadata, *_shop_columns(),
    Column('agent_id', String(26), nullable=False, comment='固定执行Agent主键，无物理外键'),
    Column('status', String(16), nullable=False, server_default='ACTIVE', comment='绑定状态ACTIVE或MIGRATING'),
    Column('revision', BigInteger, nullable=False, server_default='1', comment='绑定代次，迁移成功后递增'),
    Column('migration_id', String(26), nullable=True, comment='最近迁移操作ULID'),
    Column('migration_target_agent_id', String(26), nullable=True, comment='迁移目标Agent，完成前不替换当前机器'),
    Column('migration_started_at', DateTime().with_variant(DATETIME(fsp=6), 'mysql', 'mariadb'), nullable=True, comment='当前迁移开始时间UTC'),
    Index('uk_shop_binding_origin_hash', 'origin_type_hash', unique=True),
    Index('ix_shop_binding_agent_status', 'agent_id', 'status'),
    comment='跨流程共享的店铺固定Agent绑定', **_shop_options)

shop_browser_profile = Table('shop_browser_profile', metadata, *_shop_columns(),
    Column('browser_type', String(32), nullable=False, comment='共享浏览器类型chrome或sincerely'),
    Column('generation', BigInteger, nullable=False, server_default='1', comment='Profile重建代次'),
    Column('environment_revision', BigInteger, nullable=False, server_default='1', comment='本机运行用户环境代次'),
    Column('status', String(16), nullable=False, server_default='READY', comment='Profile资源状态READY或MAINTENANCE，不承诺登录有效'),
    Index('uk_shop_profile_origin_hash', 'origin_type_hash', unique=True),
    comment='店铺共享浏览器Profile资源，不保存Cookie', **_shop_options)

shop_login_config = Table('shop_login_config', metadata, *_shop_columns(),
    Column('login_method', String(32), nullable=False, comment='默认登录方式'),
    Column('login_account', String(256), nullable=False, server_default='', comment='默认登录账号'),
    Column('password_ciphertext', Text, nullable=True, comment='由Nacos Fernet密钥加密的页面录入密码，不回显不写执行快照'),
    Column('login_phone', String(32), nullable=False, server_default='', comment='默认登录手机号'),
    Column('otp_channel_id', String(64), nullable=True, comment='短信OTP通道标识，与业务渠道编码不同'),
    Column('revision', BigInteger, nullable=False, server_default='1', comment='登录配置修订号'),
    Index('uk_shop_login_origin_hash', 'origin_type_hash', unique=True),
    comment='店铺RPA默认登录配置及数据库加密密码', **_shop_options)

process.append_column(Column('routing_policy', String(32), nullable=False, server_default='LEGACY', comment='流程路由策略，LEGACY兼容旧入口'))
process.append_column(Column('routing_config_json', JSON, nullable=True, comment='流程路由配置，不含凭据'))
process.append_column(Column('routing_revision', BigInteger, nullable=False, server_default='1', comment='流程路由配置修订号'))
for _table in (task_plan, task_execution):
    _table.append_column(Column('origin_type', String(128), nullable=True, comment='本次绑定的上游店铺标识'))
    _table.append_column(Column('profile_id', String(26), nullable=True, comment='店铺共享Profile资源主键'))
    _table.append_column(Column('routing_policy', String(32), nullable=False, server_default='LEGACY', comment='创建时固定的路由策略'))
    _table.append_column(Column('shop_binding_id', String(26), nullable=True, comment='店铺Agent绑定主键'))
    _table.append_column(Column('binding_revision', BigInteger, nullable=True, comment='绑定代次快照'))
    _table.append_column(Column('routing_snapshot_json', JSON, nullable=True, comment='店铺路由快照，不含凭据'))
    Index('ix_' + _table.name + '_shop_binding', _table.c.shop_binding_id)
task_execution.append_column(Column('profile_generation', BigInteger, nullable=True, comment='本次执行Profile代次'))
task_execution.append_column(Column('browser_snapshot_json', JSON, nullable=True, comment='本次执行浏览器快照，历史为空时兼容读取计划'))
