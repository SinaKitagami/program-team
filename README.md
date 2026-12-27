# program-team

思惟奈ちゃんのプログラム部分。Python製、discord.pyを使用。

ライセンスは[Mozilla Public License 2.0](LICENSE)(MPL 2.0)。MPL 2.0に従えば自由に使用できますが、このままでは動きません。

This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. If a copy of the MPL was not distributed with this file, You can obtain one at <https://mozilla.org/MPL/2.0/>.

- 改変したファイルを配布するときは、そのファイルのソースコードもMPL 2.0で公開してください。
- 「思惟奈ちゃん」の名前・アイコン・キャラクターと、このリポジトリに含まれない画像などは、ライセンスの対象外です。
- 以前にMITライセンスで公開した部分の著作権表示とライセンスは、[LICENSES/MIT.txt](LICENSES/MIT.txt)にあります。

チーム☆思惟奈ちゃんメンバー以外からのPull Requestは基本的にマージしていません。

動作環境構築に関しては、[こちらのリンクから](<https://discord.com/channels/560434525277126656/1367513609999089884>)確認してください。

チーム☆思惟奈ちゃんメンバー以外の方は、お手数ですが[こちらから](<https://support.center.sina-chan.com/servicedesk/customer/portal/1/group/15/create/17>)お問い合わせください。

## 依存関係

[uv](https://docs.astral.sh/uv/)で管理しています。直接使うパッケージは`pyproject.toml`、実際に入れる版は`uv.lock`に書かれています。

| やりたいこと | コマンド |
| --- | --- |
| 環境を作る・そろえる | `uv sync` |
| Botを動かす(`config.py`とデータベースが必要) | `uv run bot.py` |
| パッケージを追加する | `uv add <名前>` |
| パッケージを削除する | `uv remove <名前>` |
| 1つだけ更新する | `uv lock --upgrade-package <名前>` |

変更したら、`pyproject.toml`と`uv.lock`を一緒にコミットしてください。

## 開発

構成と、コードや画面の書き方は[AGENTS.md](AGENTS.md)にまとめています。CopilotやClaude CodeなどのAIも、このファイルを読みます。
