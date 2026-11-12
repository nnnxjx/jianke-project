CREATE TABLE IF NOT EXISTS task_input_file (
  id VARCHAR(26) NOT NULL COMMENT '输入文件主键，应用生成的 ULID',
  process_version_id VARCHAR(26) NOT NULL COMMENT '文件绑定的流程版本 ID',
  parameter_name VARCHAR(128) NOT NULL COMMENT '对应的顶层参数名称',
  file_name VARCHAR(255) NOT NULL COMMENT '上传文件名快照',
  object_key VARCHAR(500) NOT NULL COMMENT '不可变 COS 对象路径',
  sha256 VARCHAR(64) NOT NULL COMMENT '文件 SHA-256 校验值',
  size_bytes BIGINT NOT NULL COMMENT '文件字节数',
  content_type VARCHAR(128) NOT NULL COMMENT '校验后的文件媒体类型',
  created_by VARCHAR(128) NOT NULL COMMENT '上传用户名快照',
  created_at DATETIME(6) NOT NULL COMMENT '上传时间 UTC',
  PRIMARY KEY (id),
  KEY ix_task_input_file_process_version_id (process_version_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='任务 Excel 输入文件';
