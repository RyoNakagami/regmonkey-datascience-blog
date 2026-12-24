#!/usr/bin/env python3
"""ブログ記事の公開前チェック用スキャナ（標準ライブラリのみ）。

使い方: python3 scan.py <ファイルかフォルダ> [...]（指定は必須）
認証情報の値は出力しない（種類・場所・マスク状態だけを出す）。
"""
import getpass
import re
import socket
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

BINARY = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf", ".mp4", ".mov", ".avif"}

# ---- 認証情報 ----
M = r"*•●…█"  # マスクに使われる文字
TOKENS = [  # (種類, 接頭辞, 未マスクとみなす残りの長さ)
    ("AWS access key ID", r"(?:AKIA|ASIA)", 16),
    ("GitHub token", r"(?:gh[pousr]_|github_pat_)", 20),
    ("Anthropic API key", r"sk-ant-", 20),
    ("OpenAI系 API key", r"sk-(?!ant-)(?:proj-|svcacct-)?", 20),
    ("Slack token", r"xox[abeoprs]-", 10),
    ("Google API key", r"AIza", 30),
    ("Google OAuth token", r"ya29\.", 20),
    ("GitLab token", r"glpat-", 16),
    ("Hugging Face token", r"hf_", 20),
    ("Notion token", r"(?:ntn_|secret_)", 30),
    ("PyPI token", r"pypi-", 30),
    ("npm token", r"npm_", 30),
    ("Stripe key", r"[rs]k_(?:live|test)_", 16),
    ("Tailscale key", r"tskey-", 16),
]
TOKENS = [
    (k, re.compile(rf"(?<![A-Za-z0-9])({p})([A-Za-z0-9_\-{M}]{{4,}}(?:\.{{3,}}[A-Za-z0-9_\-]*)?|\.{{3,}}[A-Za-z0-9_\-]*)"), n)
    for k, p, n in TOKENS
]
VALUES = [  # 値の部分を group(1) で取り出す
    ("Authorizationヘッダ", re.compile(r"\b(?:Bearer|Basic)\s+([^\s\"'`]{6,})")),
    ("URL内のパスワード", re.compile(r"://[^\s/:@\"'`]+:([^\s/@\"'`]+)@")),
    ("Webhook URL", re.compile(r"(?:hooks\.slack\.com/services/|discord(?:app)?\.com/api/webhooks/)([^\s\"'`)]+)")),
    ("署名付きURL", re.compile(r"[?&](?:X-Amz-Signature|X-Goog-Signature|sig)=([^&\s\"'`)]+)")),
    ("JWT", re.compile(r"\b(eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-.*]{8,})")),
    ("AWSアカウントID", re.compile(rf"arn:aws[\w-]*:[\w-]*:[\w-]*:([0-9{M}xX]{{12}}):")),
    (
        "キー名への代入",
        re.compile(
            r"(?i)[\w-]*(?:password|passwd|passphrase|secret|token|api[_-]?key|access[_-]?key|"
            r"access[_-]?key[_-]?id|private[_-]?key|credential)[\"']?\s*(?:[:=]|:=)\s*[\"']?"
            r"([^\s\"'`,;|]{6,})"
        ),
    ),
]
PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
MASK_RUN = re.compile(rf"[{M}]+|\.{{3,}}|[xX]{{4,}}|0{{8,}}")
PLACEHOLDER = re.compile(
    r"(?i)^(?:<.*|\$.*|%\w+%.*|\{\{.*|.*(?:your[_-]|example|dummy|redacted|masked|changeme|placeholder|sample).*)$"
)
CODE = re.compile(r"[()\[\]]|^(?:os\.|process\.env|env\.|var\.|local\.|secrets\.|self\.|None$|null$|true$|false$)")


def classify(value, min_len):
    """マスク状態を返す。無視してよければ None。"""
    if PLACEHOLDER.match(value):
        return "マスク済み"
    rest, n = MASK_RUN.subn("", value)
    shown = len(re.findall(r"[A-Za-z0-9]", rest))
    if n:
        return "部分マスク" if shown >= 8 else "マスク済み"
    return "未マスク" if len(value) >= min_len else None


def secrets(line):
    """[(種類, 状態, (開始, 終了))]。同じ範囲は最初の種類だけを採用する。"""
    out = []

    def add(kind, state, span):
        if state and not any(span[0] < e and s < span[1] for _, _, (s, e) in out):
            out.append((kind, state, span))

    for m in PRIVATE_KEY.finditer(line):
        add("秘密鍵", "未マスク", m.span())
    for kind, rx, n in TOKENS:
        for m in rx.finditer(line):
            add(kind, classify(m.group(2), n), m.span())
    for kind, rx in VALUES:
        for m in rx.finditer(line):
            if kind == "キー名への代入" and CODE.search(m.group(1)):
                continue
            add(kind, classify(m.group(1), 1), m.span(1))
    return out


# ---- 環境の痕跡 ----
ENV = [
    ("パス", re.compile(r"/home/|/Users/|/mnt/|/media/|/Volumes/|[A-Za-z]:\\Users\\|%home%|%Users%|(?<![\w/])~[a-z_][a-z0-9_-]+/")),
    ("ユーザー・ホスト", re.compile(r"(?i)owned by:|user name:|host ?name\b|uid=\d|\b[a-z0-9_.-]+@[a-z0-9-]+[:.]")),
    ("ネットワーク", re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])|\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b|\b[a-z0-9-]+\.(?:local|lan|internal|ts\.net)\b(?!/)")),
]
MINOR = re.compile(r"\bPID\b.{0,4}\d{3,}|\bpts/\d|\bttys?\d+|\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun) [A-Z][a-z]{2} +\d+ [\d:]{8}")
META = re.compile(rb"<metadata|inkscape:|sodipodi:|xmp:|dc:creator")


def local_values():
    vals = {"ユーザー名": getpass.getuser(), "ホスト名": socket.gethostname().split(".")[0]}
    try:
        r = subprocess.run(["git", "config", "user.email"], capture_output=True, text=True)
        vals["gitのメール"] = r.stdout.strip()
    except OSError:
        pass
    return {k: v for k, v in vals.items() if len(v) >= 3 and v != "root"}


def redact(line, found):
    for _, _, (s, e) in sorted(found, key=lambda x: -x[2][0]):
        line = line[:s] + "[伏字]" + line[e:]
    return line


def main(roots):
    if not roots:
        sys.exit("ファイルかフォルダを指定してください: python3 scan.py <パス> [...]")
    missing = [r for r in roots if not r or not Path(r).exists()]
    if missing:
        sys.exit(f"対象が見つかりません: {missing}")
    files = sorted({p for r in roots for p in ([Path(r)] if Path(r).is_file() else Path(r).rglob("*")) if p.is_file()})
    local = local_values()
    sec, real, env, minor, binary, meta, svg = [], [], [], defaultdict(list), [], [], []

    for p in files:
        ext = p.suffix.lower()
        if ext == ".svg":
            t = p.with_suffix(".tikz")
            if not t.exists():
                svg.append(f"tikzなし: {p}")
            elif t.stat().st_mtime > p.stat().st_mtime:
                svg.append(f"再生成漏れの疑い: {p}")
            continue
        data = p.read_bytes()
        if META.search(data):
            meta.append(str(p))
        if ext in BINARY:
            binary.append(str(p))
            continue
        if b"\0" in data[:8192]:
            binary.append(f"{p}（未検査のバイナリ）")
            continue
        for i, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            found = secrets(line)
            sec += [(st, f"{p}:{i}: {k}") for k, st, _ in found]
            clean = redact(line, found)
            for k, v in local.items():
                if v.lower() in clean.lower():
                    real.append(f"{p}:{i}: {k}")
            for k, rx in ENV:
                m = rx.search(clean)
                if m:
                    env.append(f"{p}:{i}: {k}: {clean[max(0, m.start() - 30):m.end() + 50].strip()}")
            if MINOR.search(clean):
                minor[str(p)].append(i)

    def show(title, rows):
        print(f"--- {title}: {len(rows)}件")
        for r in rows:
            print(r)

    for st in ("未マスク", "部分マスク", "マスク済み"):
        show(f"認証情報・{st}", [r for s, r in sec if s == st])
    show("この端末の実際の値", real)
    show("環境の痕跡", env)
    show("PID・端末・時刻（行番号のみ）", [f"{f}: {','.join(map(str, n))}" for f, n in minor.items()])
    show("目視が必要な画像など", binary)
    show("メタデータあり", meta)
    show("SVGと.tikzの対応", svg)


if __name__ == "__main__":
    main(sys.argv[1:])
