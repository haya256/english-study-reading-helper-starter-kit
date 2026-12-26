# English Study Reading Helper — Starter Kit

[Claude Code](https://claude.com/claude-code) を伴走役にして、**自分が読みたい英文**を少しずつ読んでいくためのスターターキットです。

単語帳は作りません。読んだ英文を #1 から積み上げると、その中の単語が「読めるようになった語彙」として増えていきます。

## できること

- **短く読む** — 1回は2〜3文。Claude が英文を用意し、答え合わせと解説をします
- **つまずきを覚えておく** — 前にも分からなかった単語が出たら、いつ・どの英文でつまずいたかを教えてくれます
- **語彙力を数える** — 読んだ英文と「あやふやだった」の申告から、自動で計算します。`so that` のような単語の組み合わせも記録できます
- **知っている単語だけで言い換える** — 難しい英文を、習得済みの単語だけで書き直して見せます
- **読書用ページ** — あやふやな単語をクリックして印を付け、チャットに貼る文を作れます
- **続ける** — 連続日数、目標とのペース、SNS に貼れる画像（載るのは数字と語彙1つだけ）

## 必要なもの

- Claude Code
- Python 3（追加のライブラリは不要。3.14 で動作を確認）

解説は日本語、日付は日本時間です。今のところ、英語のリーディングだけに対応しています。

## 始め方

```bash
git clone https://github.com/haya256/english-study-reading-helper-starter-kit.git
```

```bash
cd english-study-reading-helper-starter-kit && claude
```

起動したら「**始めたい**」と話しかけてください。読みたいものや目標を聞いてから、最初の英文を出します。読みたい記事の URL や、英文そのものを貼っても始められます。

## 1回の流れ

1. Claude が英文を出します（下の英文は、この説明のために作ったものです）

   > My cat sleeps all day so that she can run all night.

2. 読書用ページ（`data/en/page.html`）で読み、あやふやな単語に印を付けて、コピーした文をチャットに貼ります

   ```
   #1
   あやふやな単語: so that
   要するに: うちの猫は一日中寝る。だから一晩中走れる。
   ```

3. Claude が意味を説明し、記録します。印を付けなかった単語は「読めた」と数えます
4. 同じ単語に別の英文で出会い、そのとき読めれば「習得済み」になります

`要するに` は、きれいな訳でなくてかまいません。意味が取れているかを確かめるためのものです。

## 学習記録の置き場所

記録はすべて `data/` に入ります。**読んだ英文がそのまま入るので、公開しないでください。** `data/` は最初から `.gitignore` に入れてあります。

複数の端末で使うために記録も git に入れたいときは、次の順で行ってください。

1. **非公開の**リポジトリを自分で作り、このキットの中身を入れる（GitHub の Fork は公開になるので使わない）
2. 非公開になっていることを確かめてから、`.gitignore` の `data/` の行を `data/*/page.html` に書き換える
3. そのリポジトリは、あとから公開に切り替えない（履歴に英文が残るため）

著作権のある記事を題材にするときは、個人の学習の範囲で使ってください。

## コマンド

ふだんは Claude が実行するので、覚えなくて大丈夫です。

| コマンド | すること |
|---|---|
| `python3 companion.py stats` | 進み具合 |
| `python3 companion.py add "英文" --title 題名 --source 出典` | 英文を追加 |
| `python3 companion.py done 1 --unknown "gap=すき間"` | 読了にして、分からなかった単語を記録 |
| `python3 companion.py phrase 2 "so that"` | 単語の組み合わせを英文に付ける |
| `python3 companion.py history gap` | その単語に、いつ・どの英文で出会ったか |
| `python3 companion.py words --open` | まだ習得していない単語 |
| `python3 companion.py misses` | つまずきの履歴 |
| `python3 companion.py check "英文"` | 習得済みの単語だけで書けているか |
| `python3 companion.py page` | 読書用ページを作り直す |

## 自分に合わせる

伴走のしかたは [CLAUDE.md](CLAUDE.md) に書いてあります。1回の長さや解説のしかたなど、好みに合わせて書き換えてください。Claude に「こうしてほしい」と頼めば、代わりに書き換えてくれます。

## ファイル

- `CLAUDE.md` — 伴走の手順
- `companion.py` — 記録と集計
- `page_template.html` — 読書用ページのひな形
- `lang/en.json` — 活用・短縮形・ランクなど、英語固有の設定
- `tests/` — テスト（`python3 -m unittest discover tests`）

ランクに添えた TOEIC の目安は大ざっぱなもので、公式な対応ではありません。TOEIC は ETS の登録商標で、このキットは ETS の承認や推奨を受けたものではありません。

## ライセンス

[MIT](LICENSE)
