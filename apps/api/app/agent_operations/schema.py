from sqlalchemy import BigInteger, CHAR, Column, DateTime, Index, JSON, MetaData, String, Table, UniqueConstraint
from sqlalchemy.dialects import mysql

metadata = MetaData()
utc_datetime = DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql", "mariadb")


def identifier(length: int, *, fixed: bool = False):
    generic = CHAR(length, collation="BINARY") if fixed else String(length, collation="BINARY")
    mysql_type = mysql.CHAR if fixed else mysql.VARCHAR
    return generic.with_variant(mysql_type(length, charset="ascii", collation="ascii_bin"), "mysql", "mariadb")


operation = Table(
    "agent_operation", metadata,
    Column("id", identifier(26, fixed=True), primary_key=True, comment="操作记录主键，应用生成 ULID"),
    Column("source_system", identifier(64), nullable=False, comment="可信上报服务命名空间"),
    Column("operation_key", identifier(64), nullable=False, comment="上报端稳定操作关联键"),
    Column("operation_id", identifier(64), comment="上报端已有业务编号"),
    Column("trace_id", identifier(64), comment="调用链标识"),
    Column("agent_source", identifier(64), comment="Agent 客户端类别"),
    Column("client_instance_id", identifier(128), comment="客户端实例标识"),
    Column("source_ip", mysql.VARBINARY(16).with_variant(mysql.VARBINARY(16), "mysql", "mariadb"), comment="可信链路提供的 IPv4 或 IPv6"),
    Column("source_ip_origin", identifier(32), comment="来源地址的取得方式"),
    Column("tool_name", identifier(64), nullable=False, comment="发起操作的 MCP 工具名"),
    Column("operation_type", identifier(64), nullable=False, comment="业务操作类型"),
    Column("target_summary", JSON(none_as_null=True), comment="脱敏操作对象摘要"),
    Column("status", identifier(32), nullable=False, server_default="UNKNOWN", comment="由状态事件投影得到的操作状态"),
    Column("last_status_seq", BigInteger, nullable=False, server_default="0", comment="最新有效状态事件序号"),
    Column("started_at", utc_datetime, comment="工具开始事件发生时间 UTC"),
    Column("finished_at", utc_datetime, comment="明确终态发生时间 UTC"),
    Column("created_at", utc_datetime, nullable=False, comment="操作首次入库时间 UTC"),
    Column("updated_at", utc_datetime, nullable=False, comment="操作最近更新入库时间 UTC"),
    UniqueConstraint("source_system", "operation_key", name="uk_agent_op_source_key"),
    Index("ix_agent_op_source_created", "source_system", "created_at", "id"),
    Index("ix_agent_op_source_business", "source_system", "operation_id", "created_at", "id"),
    mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_unicode_ci",
    comment="Agent 业务操作摘要",
)

event = Table(
    "agent_operation_event", metadata,
    Column("id", identifier(26, fixed=True), primary_key=True, comment="事件记录主键，应用生成 ULID"),
    Column("agent_operation_id", identifier(26, fixed=True), nullable=False, comment="所属操作的逻辑引用"),
    Column("source_system", identifier(64), nullable=False, comment="所属操作的可信上报服务"),
    Column("event_id", identifier(64), nullable=False, comment="上报端稳定事件标识"),
    Column("event_seq", BigInteger, nullable=False, comment="操作内的事件序号"),
    Column("event_type", identifier(64), nullable=False, comment="关键事件类型"),
    Column("event_status", identifier(32), comment="事件表达的操作状态"),
    Column("payload_hash", identifier(64, fixed=True), nullable=False, comment="规范化事件内容 SHA-256"),
    Column("summary", String(500), comment="脱敏事件摘要"),
    Column("payload_json", JSON(none_as_null=True), comment="脱敏结构化事件摘要"),
    Column("error_code", identifier(64), comment="稳定业务错误码"),
    Column("execution_id", identifier(26), comment="已核验的 RPA 执行 ID"),
    Column("link_evidence_json", JSON(none_as_null=True), comment="关联证据来源、任务计划和流程版本"),
    Column("occurred_at", utc_datetime, nullable=False, comment="事件发生时间 UTC"),
    Column("received_at", utc_datetime, nullable=False, comment="服务端接收时间 UTC"),
    UniqueConstraint("source_system", "event_id", name="uk_agent_evt_source_id"),
    UniqueConstraint("agent_operation_id", "event_seq", name="uk_agent_evt_operation_seq"),
    Index("ix_agent_evt_operation_execution", "agent_operation_id", "execution_id"),
    mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_unicode_ci",
    comment="Agent 业务操作关键事件",
)
