-- 迁移 2302 → 2303（0.4 Phase 1：Finding 身份与幂等）
-- 内容：findings 去重唯一索引纳入 document_id，使「不同文档版本拥有独立 Finding」。
--   ux_findings_dedup(project_id, document_id, paragraph_index, signal_type, quote_hash)
-- 安全说明：
--   1. 旧索引 (project_id, paragraph_index, signal_type, quote_hash) 比新索引更严格：
--      已满足旧索引的数据必然满足新索引，重建不会因历史数据触发唯一冲突；
--   2. 本迁移不删改任何行，仅重建索引；
--   3. 本文件不含 BEGIN/COMMIT，由 scripts/init_db.py 包在单一事务内执行；
--      任一步失败整体回滚，user_version 保持 2302。

DROP INDEX ux_findings_dedup;

CREATE UNIQUE INDEX ux_findings_dedup
    ON findings(project_id, document_id, paragraph_index, signal_type, quote_hash);
