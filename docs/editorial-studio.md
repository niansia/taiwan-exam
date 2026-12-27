# 跨卷複核與盲解

正式卷使用已存檔的 `exam.json`。短題組使用 `tw.practice.v1`。這些工具只列出需要回看的位置，無法證明試題原創、實測等值、評分正確或審閱人彼此獨立。正式卷仍須完成原有驗證。所有輸出均供教師使用，請選用新的檔名。

## 留下每卷的比較紀錄

```powershell
python scripts/editorial_studio.py profile A.json --out A.profile.json
python scripts/editorial_studio.py audit B.json --history A.profile.json --out B.review.json
python scripts/editorial_studio.py compare A.profile.json B.json --out AB.review.json
```

每次定稿另存一份摘要。下次可在 `--history` 後列出多份檔案。摘要保留卷號、題號、科目、時間、配分、難度與比對指紋，捨去原文、答案與詳解。請使用不含姓名的識別碼並保存在本機。指紋有可能被已知短語反查，不能當作匿名化資料公開。

- `similar_story` 表示情境相同或長文本重疊。共用材料的同一題組不會因共用本身而在卷內反覆提醒。
- `shared_event_source` 表示兩題標為時事，並引用同一個來源網址。兩份卷的來源編號可以不同。請核對各題實際使用的資料及推論，例如同一任務的兩幅照片，可以分別考光照方向和視角估計。不同網址仍可能報導同一事件，舊摘要也沒有這項指紋。如需比對，請用原卷重新建立摘要。
- 題目指定的來源類型優先。未指定時，程式依各題的選材、時事和事實依據紀錄查找來源類型。只登錄在卷末、沒有對應題號的資料不列入該題。
- `similar_strategy` 會檢查命題者記錄的推理機制、操作序列及長解題路徑。即使改掉地名和數字，沿用同一策略仍可能命中。不同說法表達同一抽象結構時，仍要由審題人辨別。
- `same_item` 與 `similar_stem` 分別指向相同題文與選項、近似長題幹。改數字也可能命中。材料與推理各自必要時，可保留並註明原因。
- A/B 卷先核對題數、配分及含共讀的預估時間，再看能力、難度、題型、素材家族及能力與難度的聯合分布。分布距離是各類占比差絕對值總和的一半，0 表示相同，1 表示完全沒有交集。預估時間相差逾較長一卷的 10%，或能力、題型、難度等分布距離大於 0.2 時提醒。這些是審稿提示值。素材家族會在同一題組內去重，不要求兩卷相同。
- `missing` 列出沒有可比資訊的題號。缺漏時間不當成零，部分欄位不足時分布只比較有紀錄的部分。

## 比較同一位置的候選構想

候選檔可以是陣列。每個構想使用不同 `id`，填入題意 `prompt`、科目 `subject`、能力 `skill`、情境 `context`、來源類型 `source_family`、推理機制 `strategy`、預估難度 `level`（1 至 4）。另以 `evidence` 解釋哪項材料對推論不可或缺，`alternative` 記下須檢驗的另解或反例。可用 `operations` 依序列出解題動作。

例如同樣評量比較基準，一個構想從票價還原折扣前價格，另一個由兩批受訪者比例推回整體變化。若舊卷反覆出現折扣題，先檢查後者的分組資料是否真的必要、是否存在另一個合理解釋。

```powershell
python scripts/editorial_studio.py shortlist ideas.json --target-band 3 --history A.profile.json
```

先排除直接重複，再依重複訊號數、欄位缺漏數及難度差距排序。文字非空不表示論據正確，排名也不代表已經選定試題。

## 收集互不提示的解法

```powershell
python scripts/editorial_studio.py blind B.json --out packet.json
python scripts/editorial_studio.py reconcile B.json reader1.json reader2.json --out challenge.json
```

盲解檔只有允許的題面欄位。正式卷必須附同一版無解答的題本，含圖表題核對後才填 `checked_booklet`。請各自作答，不能把其他人的結論先給下一位。每份審閱紀錄使用這個結構，將指紋換成盲解檔的 `fingerprint`。

```json
{"reviewer":"reader1","fingerprint":"替換為實際指紋","items":[
  {"id":"q1","key":[2],"reasoning":"填寫獨立推論","issue":"記錄反例，沒有則留空","checked_booklet":true}
]}
```

選項使用從 1 起算的位置陣列，複選順序不影響比對。非選題請寫推論並人工比對評分規準。若只有一份解法，保留待審狀態。任一人提出反例、答案不一致、理由重複或漏填都要回看，不能用多數答案直接結案。改題後請重新發出盲解檔。若只改了答案，重跑比對即可。
