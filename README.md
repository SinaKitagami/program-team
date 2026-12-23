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
