# 離線自習與中斷續作

[回到 Taiwan Exam](../README.md)

本指南適用於 [2026.12.26.1 正式版](https://github.com/niansia/taiwan-exam/releases/tag/hosted-2026.12.26.1)。安裝舊版的使用者請重新下載 ZIP。也可以先到[七科自習室](https://niansia.com/exams/zh-tw/#gsat116)選一份試卷試用。

## 手上已有題本

1. 把[空白答題卡](../templates/practice.html)下載到電腦，用瀏覽器開啟。若在 GitHub 看到程式碼，點檔案頁右上方的 **Download raw file**。
2. 按「設定題本」，填名稱、題數及選項標記。每張卡支援 1 到 200 題，使用同一組選項。遇到選項組合不同的大題，可分段作答並各自下載結果。
3. 按「開始計時」。點圓圈作答，再點已選的選項可取消。點「單選」可改為多選，方框可同時選取多項。點書籤可標記想再看的題目。
4. 按「交卷核對」，貼上參考答案。每題用空格或換行隔開，同一題的多個答案連寫。四題都單選可用 `ABCD`。若第三題多選、第四題留給自己核對，輸入 `A B AC -`。想先完成作答，可整欄留白再按「編輯答案」補上。
5. 下載文字紀錄，或按「重練待複習題」。重練會保留原題號，收錄答錯、沒答或做了標記的題目。按「回到原卷結果」可以回顧第一輪。

![空白答題卡核對範例。四題中有兩題答對，第三題答錯、第四題未答，兩題會列入重練。](assets/readme/practice-preview.png)

空白卡一次保留一份作答，變更題數或選項會清空舊紀錄。使用前可先下載紀錄備份。瀏覽器限制本機儲存時，頁面會顯示警告。換裝置、換瀏覽器、移動檔案或清除網站資料都可能讓紀錄無法復原。共用電腦上，結束後請按「重新作答」清空紀錄。

## 請 AI 另外製作自習檔

在平常的學測出卷要求後面加上這一段。

> 請保留題本和詳解兩份 PDF，另外在最後檢查通過時用 finalize --practice 製作一份個人用的離線自習 HTML。

開啟自習檔後，點題號可看原卷對應的那一頁。頁面保留圖表、公式與跨頁題組，可以用前後頁按鈕翻閱。非選題可在文字欄記下解法，也可以另外用紙筆作答。交卷後點「看詳解」會切到對應的詳解頁。若有兩個以上可核對的大題，可以展開「各大題答對題數」。如需選取文字、使用螢幕閱讀器讀取題文或列印，請開啟原 PDF。

**請把自習檔當成含答案的檔案保存。** 題本和詳解頁面、選擇題答案都在同一個 HTML 裡。交卷前隱藏詳解只為方便練習，無法防止讀取答案。發給應試者時只傳題本 PDF。自習檔使用本機瀏覽器儲存作答，沒有帳號或遠端同步。下載的文字紀錄也包含答案。

選擇題只比較是否完全相符，複選順序不影響結果。非選、填充、作文保留作答供自行核對。工具不計部分給分、不批改作文，也不換算學測級分。

## 續作與檢查

同一對話中可以直接說「繼續原卷，先查已存進度，勿重做已完成的審查」。執行環境必須仍有該份卷的檔案。如果需要手動查詢，在當初產生試卷的參考資料夾執行以下指令，將 `run` 改成實際資料夾。

```sh
python scripts/hosted_status.py --run-dir run
```

- `progress` 會列出已存題數、計畫數和下一批題目 ID。使用標準 `paper-plan.json` 時可比對題型、分值與題號。
- `step` 和 `next_action` 指出要繼續出題、補證據、檢視哪一批圖片或修復哪個檔案。若有多個有效版本，加上 `--state` 指定最後一次建置回傳的狀態檔。暫停中的計時要先用 `clock --operation resume` 恢復。
- 狀態查詢只讀取檔案。查到 `final-report-found` 仍須核實交付檢查。若只剩 PDF，無法靠這個指令重建遺失的原始命題或審查紀錄。
- 批次儲存時會比對選項與答案。遇到 `subject_gate_pending` 時先修正對應題目，使用 `append_items.py --replace` 回存。選項改序後仍需重新驗算、更新詳解和審查。

完成實際審查後，使用 `build` 回傳的狀態檔做最後檢查。以下示例中的 `build-v1` 要換成當次的版本。

```sh
python scripts/run_hosted_workflow.py finalize --state run/build-v1-review-run-state.json --output run/final-check.json --practice
```

`delivery` 仍只列出題本和詳解兩份 PDF。`practice.status` 為 `ready` 才能提供 `practice.path`。若同名 HTML 已存在且內容不同，先另存舊檔後再試。完整的操作與檢核流程見[執行手冊](../references/hosted-execution.md)。

## 在本機建置預覽包

用已安裝測試相依套件的 Python，在原始碼根目錄執行以下指令。打包工具會拒絕覆蓋同名 ZIP。

```sh
python scripts/validate_attribution.py .
python scripts/build_hosted_skill.py --version local-test --output dist/taiwan-exam-hosted-local-test.zip
```

此命令只建立本機候選包，不會替換已安裝的 Skill 或發佈到 GitHub。
