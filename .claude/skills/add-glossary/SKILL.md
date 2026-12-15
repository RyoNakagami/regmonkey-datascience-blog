---
name: add-glossary
description: |
  Use this skill when the user wants to add glossary entries to a QMD post
  in the regmonkey-datascience-blog. Triggers include phrases like
  "用語集に追加して", "glossaryに追加", "Appendixに用語を足して",
  "glossary形式で書いて", "glossaryエントリを追加". This skill enforces
  the blog's glossary YAML format inside a :::{.glossary-container} block.
---

# add-glossary

`regmonkey-datascience-blog` の QMD 記事に用語集エントリを追加する skill．

## glossary の記法

glossary は以下の形式で記述する．**必ずこの形式に従うこと．**

````markdown
:::{.glossary-container}

```yaml
glossary:
  - def: 用語名 (正式名称・言い換え)
    description: |
      1文目で用語を定義する．2文目以降で仕組みや使いどころを補足する．インラインコード (`code`) は使用可能．

  - def: 別の用語
    description: |
      説明文．
```

:::
````

### 記入例（この形式を毎回の手本にする）

```yaml
glossary:
  - def: ssh -D 1080 (動的ポートフォワーディング)
    description: |
      SSH の動的ポートフォワーディング．手元の 1080 番ポートで SOCKS プロキシを起動し，そこに来た接続を SSH 接続先（踏み台）から目的のホストへ中継する．転送先はアプリが接続ごとに指定するので，転送先を1つに固定する `-L` と違い，踏み台の先にある複数のホストへ使い回せる．`-N` を付けるとリモートでコマンドを実行せず，転送だけを行う．1080 は SOCKS の慣習的なポート番号．

  - def: ネームサービススイッチ (NSS, Name Service Switch)
    description: |
      glibc が名前情報（ホスト名，ユーザー，グループなど）をどの情報源から，どの順で引くかを切り替える仕組み．設定は `/etc/nsswitch.conf` に書き，`hosts: files dns` なら `/etc/hosts` → DNS の順に引く．`getaddrinfo()` など glibc の名前解決関数はこの設定に従う．

  - def: getent hosts
    description: |
      NSS を通してホスト名を引くコマンド．アプリと同じ経路（`/etc/nsswitch.conf` に従い `/etc/hosts` → DNS）で解決した結果を表示する．「アプリから見てその名前がどの IP アドレスになるか」を確かめるのに使う．`dig` や `nslookup` は NSS を通らず DNS サーバに直接問い合わせる点が異なる．
```

## 記法の制約

- `:::{.glossary-container}` と `:::` で囲む（コロンは3個）
- コードブロックのフェンスは必ず ` ```yaml ` と ` ``` `
- `glossary:` はリストのルートキー（インデントなし）
- 各エントリは `- def:` と `description:` の2フィールドのみ
- `description:` の値は必ず `|` つきのブロックスカラー（改行を保持するため）
- 説明文は**1エントリ1行**で書く．文が複数あっても途中で改行せず，`．` でつないで1行に収める（`|` は改行を保持するので，途中で改行すると表示も改行される）
- 説明文の行は半角スペース 6 個でインデント
- 説明文は言い切り型（「〜する」「〜という」「〜のこと」）で書き，「です・ます」は使わない．句読点は `，．`
- 1文目で「何か」を定義し，2文目以降で仕組み・使いどころ・似た用語との違いを補足する
- エントリ間には空行を1行入れる
- `def:` の値はバッククォートで囲まずに書く（コマンド名も `ssh -D 1080` のようにそのまま）
- 略称・正式名称・言い換えは `def:` の後ろに半角スペース＋半角カッコで添える（例: `ネームサービススイッチ (NSS, Name Service Switch)`）
- `description:` 内ではインラインコード `` `code` `` を使用可能

## Appendix セクションへの配置

glossary は記事末尾の `## 📘 用語集` セクション内に置く．
このセクションがまだなければ末尾に追加する．

```markdown
## 📘 用語集

:::{.glossary-container}

```yaml
glossary:
  - def: 用語名
    description: |
      説明文．
```

:::
```

## エントリ追加時の手順

1. 対象ファイルを Read して現在の内容を確認する
2. `## Appendix` セクションと `:::{.glossary-container}` ブロックの有無を確認する
3. **ブロックが存在する場合**: ` ``` ` の直前（`:::` の手前）に新エントリを追記する
4. **ブロックが存在しない場合**: ファイル末尾に `## Appendix` セクションごと追加する
5. 追記後のファイルパスをユーザーに報告する

## やらないこと

- ❌ `description:` を `|` なし（フロースカラー）で書く
- ❌ 説明文を文ごとに改行して複数行に分ける（1エントリ1行）
- ❌ `def:` の値をバッククォートで囲む，全角カッコで補足を付ける
- ❌ `glossary-container` を `::::` (4コロン以上) で囲む（3コロン固定）
- ❌ `def` / `description` 以外のフィールドを追加する
- ❌ 用語の説明を要約・短縮する（ユーザーが渡した内容をそのまま使う）
- ❌ Appendix 以外の場所に glossary ブロックを置く
