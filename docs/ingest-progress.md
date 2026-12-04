# 专业版数据入库进度表

> 更新：2026-12-05凌晨（**国寿通路全打通+13款条款入库**：电商披露站API+分页语义+直链下载全验证，total=54335条分公司记录待滚动续传；平安342/347；中信保诚285/287）

## 总览

| 指标 | 当前 | 目标 |
|---|---|---|
| 覆盖保险公司 | **7 / ~90 家** | 90 家 |
| 入库产品 | **886 款**（正文入库 430 款） | 全市场在售 |
| 检索段落 | 51,101 | — |
| 免费版范围 | 30 款（锁定不变） | 30 款 |

工具链（已推送 `fec0e3d`/`86848c8`）：`tools/harvest_insurer.py`（披露页→PDF→md→batch.csv，支持 JS 拼接/详情页二级抓取/自动去重/保司归属与险种自动纠正）+ `tools/ingest.py --batch`（入库，不降级已有档位）。待采公司名册：`tools/insurer_roster.json`（30 家已列域名）。

## 已入库公司与缺口明细

> ⚠️ **平安章节待重建**：补采说明书的批次 product_id 编制错位，upsert 误配后 344 款条款正文段落被覆盖（产品行与说明书完好）。修复路径已验证：按 product_name 重下条款（官网 API attachmentType=4）→ ingest → `extract_fields.py --insurer 平安人寿`。

| 公司 | 产品 | 条款正文 | 说明书正文 | 责任免除/给付比例要点 | 条款URL | 说明书URL | 缺口说明 |
|---|---|---|---|---|---|---|---|
| 平安人寿 | 347 | 342 | 346 | 50 | 347 | 346 | 说明书346/费率306/现金价值69 已补齐（attachmentType 7/2/12 试全）；要点待整理 |
| 太保寿险 | 111 | 111 | 0 | 0 | 111 | 0 | mpdfjs 查看器链接解析+clause-only 已写进工具；披露页只挂条款无说明书 |
| 富德生命人寿 | 116 | 116 | 116 | 0 | 116 | 116 | ProductList.js JSON 清单直采；要点待人工整理 |
| 中信保诚人寿 | 287 | 252 | **43** | **6** | 287 | **6** | 互联网专属条款无配对说明书；要点待人工整理；36 款条款转文本失败待修（图片型PDF） |
| 中意人寿 | 35 | 35 | 35 | **9** | 35 | 35 | 披露页只挂条款，部分产品缺说明书链接；要点待整理 |
| 中英人寿 | 9 | 9 | 9 | 9 | 9 | 9 | 免费版30款中的部分；另有~50款在第一波因早版本工具缺陷未重采，待补 |
| 同方全球人寿 | 6 | 6 | **2** | 6 | 6 | **3** | 4 款缺说明书正文、3 款缺说明书URL（披露页未挂） |

**全库共性缺口**：①新入库 307 款无「责任免除/给付比例」要点（免费30款的要点是人工整理的，专业版条款对比功能对新公司会显示"尚未收录"——引擎已有如实兜底）；②现金价值表仅 2 款支持利益演示（既有已知限制）。

## 待采公司（已摸到入口，按可跑性排序）

| 波次 | 公司 | 入口线索 | 状态 |
|---|---|---|---|
| 3 | 人保寿险 | e-chinalife.com/xxpl/gsgk/cpjbxx/（62KB 页无直链无接口，需渲染或找列表接口） | 待适配 |
| 3 | 泰康人寿 | publicinfo/ 全系 404（站点改版），需重新找披露入口 | 待适配 |
| 3 | 泰康人寿 | taikanglife.com/publicinfo/（PDF 直链，已见条款样本） | 待适配 |
| 3 | 富德生命 | ✅ 已入库 116 款（/global/ProductList.js JSON 清单） | **完成** |
| 4 | 信泰人寿 | xintai.com/information | 待适配（250KB页面无直链，JS渲染） |
| 4 | 平安人寿 | ✅ 已入库 347 款（getProductList POST + getPlanClausePdf 下载） | **完成** |
| 中国人寿 | 7(全量滚动中) | 7 | — | 1 | 7 | 0 | **通路全打通**：group.e-chinalife.com POST-JSON `o2s-iums-ims/web/foreign/infoAnnounceMgt/infoReview/loadPublishProductRiskInfoNew`（queryPageNum=条数/startPage=页码，total=54335条分公司记录，条款直链productcdn showPdf?polCode=；备用queryProductRs）· 下轮从第34页断点续传 |
| 泰康人寿 | 0 | — | — | — | — | — | 产品列表API(/mobile/queryService/pubProduct/*)需签名token，静态页面是壳，待拿签名算法或人工清单 |
| 新华人寿 | 0 | — | — | — | — | — | 产品条款不挂公开列表，只散见产品公告PDF（node/400），可作公告聚合源但不适合批量入库；待确认官方条款查询页 |
| 友邦/太平 | 0 | — | — | — | — | — | 入口未命中，待继续搜 |
| — | 其余 ~80 家 | 名册已列 30 家 | 逐家找披露页 |

## 每波操作规程（已验证）

```bash
python3 tools/harvest_insurer.py --insurer "<公司全称>" --list-url "<披露页URL>" [--crawl-detail] --out <目录>
python3 tools/ingest.py --batch <目录>/batch.csv --docs-dir <目录>/docs --catalog kb/catalog.db
# 门禁：免费版必须仍=30；按公司分组核对条款/说明书/要点三列；通过才 commit kb/catalog.db 推送
```
