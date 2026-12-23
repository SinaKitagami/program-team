# program-team

思惟奈ちゃんのプログラム部分。Python製、discord.pyを使用。

ライセンスはMITライセンス。MITライセンスに従えば自由に使用できますが、このままでは動きません。

チーム☆思惟奈ちゃんメンバー以外からのPull Requestは基本的にMargeしていません。

動作環境構築に関しては、[こちらのリンクから](<https://discord.com/channels/560434525277126656/1367513609999089884>)確認してください。

チーム☆思惟奈ちゃんメンバー以外の方は、お手数ですが[こちらから](<https://support.center.sina-chan.com/servicedesk/customer/portal/1/group/15/create/17>)お問い合わせください。

## 依存関係

[uv](https://docs.astral.sh/uv/)で管理しています。直接使うパッケージは`pyproject.toml`、実際に入れる版は`uv.lock`に書かれています。

| やりたいこと | コマンド |
| --- | --- |
| 環境を作る・そろえる | `uv sync` |
| Botを動かす | `uv run bot.py` |
| パッケージを足す | `uv add <名前>` |
| パッケージを外す | `uv remove <名前>` |
| 1つだけ更新する | `uv lock --upgrade-package <名前>` |

変更したら、`pyproject.toml`と`uv.lock`を一緒にコミットしてください。

## テスト

`tests/offline`は、Discordにつながずに`bot.py`を起動し、全部のCogの読み込み、スラッシュコマンドの定義、DBへの接続を確かめます。

用意するもの:

- リポジトリに無いファイル(`database.py`、`my_module/dpy_interaction.py`、`cogs/m10s_api.py`、`cogs/slash/pjsekai_music_select.py`、`pjsekai_musics.json`)。`config.py`は要りません
- `127.0.0.1:3306`で動く、捨ててよいMariaDB 10.11。`sina_test`というDBを毎回作り直します
- 表の定義のSQLを置いたフォルダー。名前順に流します

| 環境変数 | 値 |
| --- | --- |
| `TEST_DB_SCHEMA` | 表の定義のフォルダー |
| `TEST_DB_USER` | 省くと`root` |
| `TEST_DB_PASSWORD` | 省くと空 |

| やりたいこと | コマンド |
| --- | --- |
| 全部流す | `uv run pytest` |
| 1つのCogだけ読み込む | `uv run pytest -k "test_load_cog and syouma"` |
