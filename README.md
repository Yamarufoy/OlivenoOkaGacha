# オリーブの丘 予算ガチャ（GitHub Pages版）

GitHub Pagesで動作する静的Webアプリです。画面はHTML/CSS/JavaScriptのみで動作し、公式メニューの取得はGitHub Actionsが担当します。

## GitHubへの公開手順

1. GitHubで新しいリポジトリを作成します（例：`olive-no-oka-gacha`）。公開設定は **Public** を推奨します。
2. このフォルダー内のファイル・フォルダーをすべてリポジトリ直下へアップロードしてコミットします。`.github/workflows/update-menu.yml` も含めてください。
3. リポジトリの **Settings → Actions → General → Workflow permissions** を開き、`Read and write permissions` を選んで保存します。
4. **Actions** タブで `Update official menu data` を選び、`Run workflow` を一度実行します。成功すると `data/menu.json` が作成・更新されます。
5. **Settings → Pages** を開き、`Deploy from a branch`、Branchを `main`、Folderを `/(root)` にして保存します。
6. 数分後に表示される `https://<GitHubユーザー名>.github.io/<リポジトリ名>/` を開きます。

## メニュー更新

GitHub Actionsが6時間ごとに公式サイトを確認し、メニューデータに変更があれば `data/menu.json` を更新します。Actionsタブから手動実行もできます。

## 注意事項

- GitHub Pages自体はPythonを実行できないため、公式サイトのスクレイピングはGitHub Actions上で行います。
- 初回はActionsの手動実行を行ってからPagesを確認してください。
- 公式サイトのHTML構造変更、通信制限などで取得に失敗する場合があります。失敗時は前回のJSONが残るため、公開中のページは通常そのデータで動作します。
- 店舗によって取扱商品・税込価格が異なる場合があります。
- アルコール類は抽選対象外です。
- 非公式の個人利用向けツールです。公式サイトの利用条件・負荷に配慮して利用してください。

公式メニュー：https://www.olivenooka.jp/menu/index.html
