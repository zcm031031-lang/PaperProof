-- 迁移 2301 → 2302（阶段二 P1：正文引用检查）
-- 内容：为 documents 增加正文引用检查诊断字段。
--   citation_sync_detail_json：逐次出现记录、缺失引用、未被引用文献、覆盖声明等；
--   citation_sync_checked_at：最近一次检查时间（不代表内容真实性）。
-- 约定：
--   1. 本文件不含 BEGIN/COMMIT，由 scripts/init_db.py 包在单一事务内执行；
--   2. 任一步失败整体回滚，user_version 保持 2301；
--   3. 全部检查通过后才由 init_db 写入 2302；
--   4. 不新建表，避免破坏既有外键/触发器/审计/唯一约束。

ALTER TABLE documents ADD COLUMN citation_sync_detail_json TEXT;
ALTER TABLE documents ADD COLUMN citation_sync_checked_at TEXT;
