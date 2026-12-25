"""DOCX 解析、参考文献章节识别与确定性匹配（阶段二 P0）。

本包内全部函数均为纯计算：不访问数据库、不发起网络请求、不读写文件。
文件读取与数据库写入分别由 ``services.paper_service`` 与 ``services.sync_service`` 负责。
"""
