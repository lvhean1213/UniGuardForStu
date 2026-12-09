# 测试与验证

## 本地命令

```bash
python -m pip install -e ".[dev,ocr]"
python -m compileall -q app.py src tests benchmark
pytest --cov=uniguard --cov-report=term-missing --cov-report=xml
python -m benchmark.evaluate_v0_4
python -m benchmark.evaluate_ocr --bilingual --lang chi_sim+eng --output benchmark/results/ocr.json
python -m uniguard.storage --db /tmp/uniguard-validation.sqlite3 migrate
python -m uniguard.storage --db /tmp/uniguard-validation.sqlite3 status
python -m uniguard.storage --db /tmp/uniguard-validation.sqlite3 backup --output /tmp/uniguard-validation-backup.sqlite3
python -m pip wheel --no-deps . --wheel-dir dist
```

Windows 请把 `/tmp/…` 换成新的本地临时路径。备份目标必须不存在。OCR 命令需要真实 Tesseract 和语言包；常规 pytest 可在没有 OCR 可执行文件时运行，OCR 评分逻辑采用确定性单元测试，真实 OCR 在单独 CI job 中验证。

## 覆盖范围

| 测试 | 验证内容 |
|---|---|
| 既有 V0.1–V0.6 测试 | 解析、分类、规则、金额、订单关联、OCR 回退、证据定位、高亮、原件不变 |
| `test_workspace.py` | 项目/批次 CRUD 与归档、整数分输入、预算上下限、状态守卫、重启恢复 |
| 同文件并发测试 | 独立连接同时提交时不能超占预算；预审后的重复发票实时拦截 |
| 服务隔离与原件测试 | 跨批次材料关联拒绝、上传原子回滚、文件哈希完整性、重复号码/内容检测 |
| 人工复核测试 | 多配对保存、修正记录、原始值保留、配对失效、旧报告过期 |
| 导出测试 | ZIP 内容、原件哈希、Excel/CSV 公式转义、报告过期提示、不含原件选项 |
| 迁移测试 | v1→v2、重复迁移、失败回滚、未来版本拒绝、备份恢复、外键 |
| `test_workspace_ui.py` | 实际 Streamlit 脚本创建项目/批次、已有数据、预审保存、下载、PDF 预览、旧页面入口 |
| `test_ocr_evaluation.py` | CER、字段评分、引擎失败、扫描 PDF 构造、路径边界、OCR 小数空格 |
| 链接基准 | 原有 12 个合成交易关联案例，非精确匹配返回失败退出码 |
| OCR job | 真实 Tesseract 执行 7 个中英文合成样本，输出指标及每例识别文本 |

CI 为 Python 3.11/3.12 分别保存 JUnit XML、coverage.xml；OCR job 保存 `synthetic-ocr-results`。所有测试数据均为生成或合成数据。测试覆盖不代表消除了所有缺陷；真实票据、机构政策及多用户访问控制需要独立验证。

## 手工验收建议

1. 新建两个项目，每个创建两个批次，确认筛选及仪表盘互不混淆。
2. 上传脱敏发票/付款/报销单，核对原文、来源页和 OCR 状态；修正一个金额并确认配对。
3. 录入多项费用，设置分类限额；修改内容后确认旧报告过期。
4. 提交→确认→报销，观察占用只计一次；另一批次退回/取消后余额释放。
5. 导出 ZIP，解压检查原件、表格和报告；重启应用确认历史仍在。
6. 执行备份并指向副本启动，确认项目、金额、材料与历史一致。

完整流程由服务集成测试覆盖；Streamlit AppTest 覆盖主要交互，不等同于跨浏览器视觉验收或真实学校报销验收。

## V0.7 本地验证记录（2026-12-09）

- Python 3.12.16：121 项测试通过；`uniguard` 语句覆盖率 92.24%（CI 最低门槛 85%）。
- 原有合成交易关联基准：12/12 场景精确匹配。
- Tesseract 5.5.0，`chi_sim+eng`：7 个合成扫描样本全部运行，归一化 CER 0.0、关键片段召回率 1.0、4 个标注字段准确率 1.0。仅为上述生成样本的实测值。
- 数据库 CLI：迁移至 schema 2，`integrity=ok`，在线备份成功。
- 编译检查和 `git diff --check` 通过；0.7.0 wheel 构建成功。
- GitHub Actions 在 PR 中提供独立 Python 3.11/3.12 验证及 OCR artifact；以对应提交的实际检查状态为准。
