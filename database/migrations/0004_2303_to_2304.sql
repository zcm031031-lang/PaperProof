-- 迁移 2303 → 2304（0.4 Phase 2A：教师复核指向具体学生回应事件）
-- 内容：为 reviews 增加 in_response_to_review_id，并建立按被引用回应回查的部分索引。
-- 语义（ADR-023 D-02/D-04，服务层校验）：
--   role='teacher' 且 action_type='teacher_decision' 的行必须非空，指向其审阅的
--   student_submission 事件；student 行为 NULL。FK 只保证被引用行存在，
--   「确为学生回应 / 同一 finding / 同一 project / 无非法链」由服务层在同一写事务内校验。
-- 安全说明：
--   1. 新列可空、无默认值 ⇒ 历史行该列为 NULL，旧数据完全兼容；
--   2. 本迁移只加列与索引，不修改任何既有行；
--   3. 本文件不含 BEGIN/COMMIT，由 scripts/init_db.py 包在单一事务内执行；
--      任一步失败整体回滚，user_version 保持 2303；
--   4. 回滚见 database/migrations/rollback/0004_2304_to_2303_rollback.sql。

ALTER TABLE reviews ADD COLUMN in_response_to_review_id INTEGER REFERENCES reviews(id);

CREATE INDEX idx_reviews_in_response
    ON reviews(in_response_to_review_id)
    WHERE in_response_to_review_id IS NOT NULL;
