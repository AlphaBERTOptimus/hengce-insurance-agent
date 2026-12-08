# 条款结构化字段

第一批（HC-F30-01、02、03、04、07、10、11、12、14、15）和第二批意外、津贴（HC-F30-05、06、13、17、18）的保障责任、给付比例、责任免除。每款一个 `HC-F30-XX.json`，两批一起写入 `items.db`。

附表里单独成表的「伤残等级与保险金给付比例关系表」和「人身保险骨折程度与保险金给付比例表」按原表切片，不把后面的伤残代码表带进来。

中英 02 的费率表文本层没有 Unicode 映射。300dpi 渲染后做了 OCR，抽查年龄 0 岁、1 岁的若干格，OCR 与画面读数不一致，转写不入库，只保留原始 PDF。

引文只从 `kb/sources/<产品编号>/clause.txt` 切片。这份 txt 是保险公司官网公开信息披露里的条款 PDF，用 `pdftotext -layout -enc UTF-8` 抽出的原文，含分页符。名称、章节号、金额原文都必须是这份原文里的连续文字。对不上的写「数据补充中」，引文留空。

## 产品

| 字段 | 含义 |
|---|---|
| product_id | 免费版产品编号，如 HC-F30-01 |
| product_name | 产品名称，与目录一致 |
| insurer | 保险公司全称 |
| category | 险种：重疾、医疗、寿险 |
| filing_no | 目录里的备案号 |
| batch | 本批为 1 |
| source_text | 条款原文。见下表 |
| files | 条款、费率表、现金价值表，以及披露页上的其他正式表 |
| gaps | 本款没有入库的材料及原因 |
| items | 条目数组 |

### source_text

| 字段 | 含义 |
|---|---|
| doc_kind | 固定为「保险条款」 |
| filename | 条款 PDF 相对 `local-test/` 的路径 |
| text_file | 抽出的原文 txt，引文按这个文件的字符位置切片 |
| url | 条款 PDF 的官网地址 |
| listing_page | 挂出该文件的公开信息披露页 |
| sha256 | PDF 的 SHA-256 |
| text_sha256 | txt 的 SHA-256 |
| pages | 分页符个数加 1，即 PDF 页数 |

### files 里的一份材料

| 字段 | 含义 |
|---|---|
| kind | 保险条款、费率表、现金价值表，或披露页上的其他名称（如「基本保险金额表」） |
| status | 「已入库」或「数据补充中」 |
| url | 官网文件地址。没有文件时为空，不编造 |
| listing_page | 公开信息披露页 |
| filename | 原始文件路径。缺失时为空 |
| text_file | 文本转写路径。PDF 用 pdftotext；xls/xlsx 按单元格转成制表符分隔文本 |
| sha256 | 原始文件的 SHA-256 |
| bytes | 原始文件字节数 |
| reason | 缺失原因，或文本层无法读取的说明。没有则空字符串 |

文本层无法读取时，原始文件仍算已入库，reason 写明未把乱码当作引文。单元格转写不接入利益演示。利益演示仍只展示每一格都能在已入库说明书正文里对上的现金价值。

## 条目 items

| 字段 | 含义 |
|---|---|
| item_id | `{产品编号}-{duty\|ratio\|excl}-{三位序号}`。000 且状态为数据补充中，表示这一类没有条目 |
| kind | 保障责任、给付比例、责任免除 |
| status | 已入库，或数据补充中 |
| name | 条目名称。已入库时必须是引文里的连续文字；标题在 PDF 里断行时，只保留标题行上连续出现的那一段。取不到时写「数据补充中」 |
| quote | 原文引文，等于 `clause.txt[char_start:char_end]`。数据补充中时为空 |
| section | 条款编号（如 2.1、2.4.1）或原文里的表名（如保障计划表）。编号必须出现在条款原文中。没有编号时写「数据补充中」 |
| item_label | 条号，如 `1、`、`（1）`、`2.4.1`。必须出现在引文中。没有则空 |
| page | 引文起始页，从 1 起，按 txt 里的分页符计算 |
| page_end | 引文结束页 |
| char_start / char_end | 引文在 clause.txt 中的字符区间，含起始、不含结束 |
| source_file | 条款 txt 路径 |
| source_url | 条款 PDF 的官网地址 |
| figures | 数值。见下表。没有则为空数组 |
| reason | 数据补充中的原因。已入库时为空 |

给付比例有两类：条款里单独成节或单独成行的给付比例；以及保障责任引文里已经写明百分数、元、万元或倍数时，用同一段引文再记一条给付比例。没有写出数字的，不把「按基本保险金额给付」写成 100%。

### figures

| 字段 | 含义 |
|---|---|
| raw | 引文中的原文字，如 `30%`、`1 万元`、`600 元`、`4倍`。空白与引文一致 |
| value | 从 raw 读出的数字。`1 万元` 的 value 是 1，不是 10000 |
| unit | `%`、`元`、`万元` 或 `倍` |
| quote_index | raw 在 quote 中的起始下标。`quote[quote_index:quote_index+len(raw)]` 必须等于 raw |

## items.db

SQLite，由 `tools/build_structured.py` 生成。

| 表 | 内容 |
|---|---|
| source_texts | 条款原文全文，按产品编号和文件种类 |
| source_files | 与 JSON 的 files 相同 |
| clause_items | 与 JSON 的 items 相同，不含 figures |
| item_figures | 数值，用 item_id 连回条目 |

## 校验

`python3 tools/validate_structured.py` 检查：引文等于原文切片、名称和条号在引文中、章节号在原文中、页码与分页符一致、每个数值的 raw 就在引文的记录位置上、原始文件哈希和文件头正确。测试在 `tests/test_structured_clauses.py`。
