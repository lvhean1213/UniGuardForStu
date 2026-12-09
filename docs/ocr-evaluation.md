# OCR 评测

V0.7 提供真实 Tesseract 执行的离线评测工具。CI 安装英文及简体中文语言包，运行 **7 个合成扫描样本**：英文清晰发票、扫描 PDF 付款凭证、低对比度、轻微模糊、轻微旋转，以及中文发票、中文付款扫描 PDF。样本运行时生成，不使用真实学生或财务文件。

```bash
python -m pip install -e ".[dev,ocr]"
# Ubuntu/Debian:
# sudo apt-get install tesseract-ocr tesseract-ocr-eng tesseract-ocr-chi-sim
python -m benchmark.evaluate_ocr --bilingual --lang chi_sim+eng --output benchmark/results/ocr.json
# 仅安装英语语言包时：
python -m benchmark.evaluate_ocr --lang eng --output benchmark/results/ocr-eng.json
```

指标：

- **字符错误率 CER**：先做 Unicode NFKC、忽略大小写、移除空白，再计算 Levenshtein 距离 / 真值字符数，按字符微平均；插入过多时可大于 1。
- **关键片段召回率**：标注号码/金额片段是否出现在识别文本中。仅衡量片段出现，不代表字段关联正确。
- **字段准确率**：在提供 `expected_fields` 的样本上调用现有字段提取器，与金额、发票号、订单号真值精确比较（同样做文本规范化）。未标注字段的样本不进入分母；没有字段真值时为 null。
- **引擎失败数**：安装/语言数据/调用失败单独报告，不能把未运行 OCR 当成通过。原生文本 PDF 的 `not_needed` 不算 OCR 成功。

默认门槛 CER ≤ 0.15、片段召回率 ≥ 0.90、字段准确率 ≥ 0.80、引擎失败数 = 0。任一不达标返回非零退出码。CI 将结果 JSON 作为 `synthetic-ocr-results` artifact 保存；报告包含每个样本的原始识别文本、引擎状态和指标。门槛用于回归检测，不是财务或行业准确率标准。

## 自有脱敏数据

将图像/扫描 PDF 和 manifest 放在同一个目录，所有材料必须在该目录内，禁止通过 `../` 引用目录外的文件。应获得使用授权并先脱敏；评测过程不上传文件。

```json
{
  "schema_version": 1,
  "name": "consented-redacted-invoices",
  "synthetic": false,
  "samples": [
    {
      "id": "invoice-001",
      "file": "发票001.png",
      "expected_text": "电子发票\n发票号码：87654321\n发票金额：128.50",
      "expected_tokens": ["87654321", "128.50"],
      "expected_fields": {"invoice_id": "87654321", "amount": "128.50"}
    }
  ]
}
```

```bash
python -m benchmark.evaluate_ocr --manifest /private/redacted/manifest.json --lang chi_sim+eng --output /private/redacted/results.json
```

真值需要独立人工转录，不能从被评测 OCR 输出复制。每个样本必须有非空真值和唯一 ID。文件名会影响既有启发式分类器，应使用具有代表性的命名并记录该因素。未来开展真实评测时还需按学校、票种、扫描质量分层并留出测试集。

**本仓库没有真实票据测试集，合成指标不用于推断真实 OCR 准确率。** 中文仅两个清晰生成样本，英语五个样本也远不足以代表实际材料分布。OCR 文字框未保存，延续 V0.6 的页面级 OCR 证据预览，不推测坐标。
