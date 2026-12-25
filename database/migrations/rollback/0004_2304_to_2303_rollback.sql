-- 回滚 2304 → 2303（撤销 0.4 Phase 2A：reviews.in_response_to_review_id）
-- 使用方式：在**隔离的**数据库副本上，由调用方包在单一事务内执行本脚本，
--          提交成功后再把 user_version 写回 2303（本文件不写版本位，与正向迁移一致）。
-- 方案：DROP COLUMN（不重建表）——已实测 SQLite 3.45.1 支持，但**必须先删索引**，
--       否则报 "error in index ... after drop column"。不重建表的好处：
--       既有触发器、唯一索引、外键与其他列数据都不会被重建或丢失。
-- 回滚后状态：reviews 恢复 14 列（无 in_response_to_review_id），
--            索引 idx_reviews_in_response 消失，其余索引/触发器不变，
--            user_version = 2303，历史行原本该列为 NULL，无需数据修复。

DROP INDEX idx_reviews_in_response;

ALTER TABLE reviews DROP COLUMN in_response_to_review_id;
