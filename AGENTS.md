# 開発の決まり

思惟奈ちゃん(Discord Bot)のコード。Python 3.12、discord.py。説明・コメント・コミット・PR・レビューは日本語で書く。

このリポジトリは公開なので、トークン・パスワード・利用者の情報・公開していないファイルの中身を、コードにもコミットやPRにも書かない。

## 置き場所

| 場所 | 中身 |
| --- | --- |
| `cogs/` | 機能ごとのCog。コマンドとイベントの受け口 |
| `cogs/operations/` | `/manage`から使う運営用の操作 |
| `core/` | 複数の機能で使う土台と、大きな機能の中身 |
| `core/ui/` | 画面・ボタン・入力画面の部品。`from core import ui`で使う |
| `core/ids.py` | サーバー・チャンネル・人のIDと、固定のURL |
| `core/names.py` | 権限やバッジの日本語の名前。Discordの画面の表記に合わせる |
| `core/errors.py` | 例外の分類と、利用者に見せる失敗の理由 |
| `core/util.py` | 文字を切る、権限を確かめるなどの小さな関数 |

- 新しく書く前に、同じことをする部品が`core/`に無いか探す。
- 新しいCogは`cogs/_template.py`を写して作り、`core/bot.py`の`COGS`に名前を足す。
- `config.py`、`cogs/web_api.py`、`cogs/pjsekai.py`、`core/checker.py`、`core/omikuji.py`、画像とフォントは公開していない。無いと動かない機能がある。

## コマンド

- スラッシュコマンドだけを作る。`core/slash.py`の`slash.command`か`slash.Group`を使う。メソッドは`self`の次に`slash.Context`を受け取る。
- 必須の引数を作らない。型を`str | None`などにし、省略されたら`ctx.ask`の入力画面で聞く。
- サーバーの中だけで使うものには`slash.guild_only()`を付ける。
- 必要な権限は`app_commands.checks.has_permissions`などで実行時に確かめる。`default_permissions`は表示を絞るだけで、サーバーの設定で変えられる。
- 3秒以内に返事ができない処理の前に`ctx.defer()`を呼ぶ。
- できなかったときは、`ctx.fail`で理由と次にすることを伝える。
- 運営用の操作はコマンドを増やさず、`core/operations.py`の`operation`で`/manage`に足す。使える人を`Role`で必ず決める。
- 名前を変えたら、以前の名前を`core/util.py`の`OLD_ALIASES`に残す。使用を止める設定が、名前で保存されているため。

## 画面

- 返事はComponents V2で作る。埋め込み(Embed)は使わない。
- 情報を見せる画面は`core/card.py`の`Card`、短い返事は`ctx.send("文")`か`ui.note`、操作できる画面は`ui.Screen`などの`core/ui/screens.py`のクラスを使う。
- 画面を直接組み立てるときは、`discord.ui.LayoutView`ではなく`ui.Layout`を使う。Discordの大きさの上限に収まるように切ってくれる。
- 入力画面は`ui.Form`と`ui.text_input`・`ui.pick_input`で作る。`ui.Screen`から開くときは`self.form`を使い、送るときにも権限を確かめる。
- 再起動の後も押せるボタンは`discord.ui.DynamicItem`で作り、`callback`に`@ui.reports_errors`を付ける。押した人の権限は、押されたときに確かめる。
- 利用者の書いた名前や文は、装飾が効かないように`core.card.plain`を通す。通知を飛ばす必要が無ければ、`allowed_mentions`は`discord.AllowedMentions.none()`にする。

## 文言

- 短い普通の言葉で書く。日本語と英数字の間に空白を入れない。
- Botのことは「思惟奈ちゃん」と書く。「私」「Bot」は使わない。
- コマンドの説明は「〜します。」。入力欄の説明はです・ます調で、文末に「。」を付けない。
- 言葉をそろえる:「削除」「追加」「入力」「ボイスチャンネル」、確認をやめるボタンは「キャンセル」、役職は「付与」と「外す」。
- 権限や設定の名前は、Discordの日本語の画面のとおりに書く。

## データと外部との通信

- DBは`bot.cursor`(`core/db.py`)で読み書きする。値は必ず`%s`で渡し、SQLの文に埋め込まない。いくつかの変更をまとめるときは`transaction()`を使う。
- 利用者とサーバーの設定は`bot.settings`を通す。直接書くと、メモリに残した古い値が使われる。
- 運用中に変えるものはDBに置く。`config.py`には、秘密の値と、起動に要る値だけを置く。
- DBの表や列を変えるときは、PRにその内容と、コードより先に当てる必要があるかを書く。
- 決まった相手との通信は`bot.session`を使う。利用者が指定したURLには、必ず`core/outbound.py`を通してつなぐ。
- 画像の加工など時間のかかる処理は`asyncio.to_thread`で行い、大きさと同時に動かす数に上限を付ける。

## 例外とログ

- 想定できる失敗は、理由を利用者に伝える。Discordとの通信の失敗は`core.errors.REQUEST_ERRORS`で受ける。
- 想定していない例外は捕まえずに上げる。`core/errors.py`が利用者への案内と記録を行う。
- 失敗しても続けてよい処理は、`except: pass`ではなく`with contextlib.suppress(...)`で書き、中身はその処理だけにする。
- ログは`logging`で残す。例外は`exc_info`を付ける。投稿の本文やトークンは残さない。

## 書き方

- 1行は120文字を目安にする。
- 名前で分かるように書き、コメントは最小限にする。名前だけで分からない関数やクラスには、1〜2行のdocstringを付ける。
- 使わなくなったコードは、コメントにして残さず消す。
- PEP 8とPEP 257に合わせる。自作の例外の名前は、末尾を`Error`にする。
- 値が無いかもしれない変数や、途中で型の変わる変数には型を書く。

## 検査

設定は`pyproject.toml`にある。次の3つを、どれも指摘0件にしてから出す。

- `ruff check .`
- `pyright`
- `bandit -q -c pyproject.toml -r . -x ./.venv`

対象外にした規則と理由:

- 全角を2文字と数える行の長さ(`E501`)、docstringの無い関数と文末のピリオド(`D1`・`D4`):日本語と、コメントを最小限にする決まりに合わない。
- 引数や例外の書き方の好み(`FBT`・`TRY003`・`TRY300`・`TRY301`・`PLR`・`PTH`・`ASYNC109`):動きの良し悪しに関わらない。
- 使わない引数(`ARG002`):discord.pyのメソッドを上書きするときに、同じ形にする必要がある。
- 乱数(`S311`):ゲームやくじにだけ使う。秘密の値を作るときは`secrets`か`os.urandom`を使う。
- 広い例外の受け止め(`BLE001`)、SQLの組み立て(`S608`)、`exec`(`S102`)、待ち受けの指定(`S104`):必要なファイルだけで外している。SQLに組み込んでよいのは、コードで決めた表と列の名前だけ。

## 依存関係

- uvで管理する。`uv add`・`uv remove`・`uv lock --upgrade-package`で変え、`pyproject.toml`と`uv.lock`を一緒にコミットする。手で書き換えない。
- `davey<0.2`は、discord.pyが新しい版に対応するまで外さない。外すとボイスチャンネルの音が出なくなる。

## コミットとPR

- 1つの目的ごとに分け、題名は「何をどうするか」を短く書く。
- PRは`.github/PULL_REQUEST_TEMPLATE.md`の見出しに沿って書く。
- CodeQLの新しい指摘は、直すか、問題の無い理由をPRに書く。

## レビュー

次の順に見る。好みの違いや、動きに関わらない細かい点は書かない。

1. 権限の確認の漏れ、利用者の入力の扱い、公開してはいけない情報
2. 不具合。`await`の忘れ、`None`、イベントループを止める処理、同時に押されたときや途中で失敗したときの動き
3. DBと以前のデータとの互換
4. 上の決まりとの違い、既にある部品との重複
