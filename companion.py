#!/usr/bin/env python3
"""言語学習の伴走: 読んだ英文を積み上げ、そこから単語の習得状況を計算する。

単語の状態は保存しない。英文と「分からなかった」の申告 (marks) だけを保存し、毎回計算する。
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OK, PARTIAL, UNKNOWN = "OK", "部分的", "未習得"
WEIGHT = {OK: 1, PARTIAL: 0.5, UNKNOWN: 0}

TZ = timezone(timedelta(hours=9))  # 日本時間。クラウドで動かしても、日付と連続日数がずれないようにする


def today_():
    return datetime.now(TZ).date()


class Lang:
    """言語ごとの違い（単語の区切り・活用・ランク）をここに閉じ込める。"""

    def __init__(self, code, overrides=None, names=()):
        self.cfg = json.loads((ROOT / "lang" / f"{code}.json").read_text(encoding="utf-8"))
        self.forms = {f: base for base, fs in self.cfg["irregular"].items() for f in fs.split()}
        self.forms.update(overrides or {})
        self.names = {n.lower() for n in names}
        self.fixed = set(self.cfg["not_inflected"])

    def tokens(self, text):
        """小文字の語形のリスト。短縮形は開き、固有名詞と数字は除く。"""
        out = []
        for w in re.findall(r"(?<!\w)[^\W\d_]+(?:'[^\W\d_]+)*'?", text.lower().replace("’", "'")):
            w = w.rstrip("'")
            if w in self.names:
                continue
            if w in self.cfg["contractions"]:
                w = self.cfg["contractions"][w]
            else:
                for suf, rep in self.cfg["suffixes"].items():
                    if w.endswith(suf) and len(w) > len(suf):
                        w = w[: -len(suf)] + rep
                        break
            out += [p for p in w.split() if p not in self.names]
        return out

    def candidates(self, form):
        """規則変化とみなしたときの原形の候補。"""
        if form in self.fixed:
            return []
        c = []
        if form.endswith("ies"):
            c.append(form[:-3] + "y")
        if form.endswith("es"):
            c.append(form[:-2])
        if form.endswith("s") and not form.endswith("ss"):
            c.append(form[:-1])
        if form.endswith("ied"):
            c.append(form[:-3] + "y")
        for suf in ("ed", "ing"):
            if form.endswith(suf):
                stem = form[: -len(suf)]
                c += [stem, stem + "e"]
                if len(stem) > 2 and stem[-1] == stem[-2]:
                    c.append(stem[:-1])
        return [x for x in c if len(x) >= 3]

    def lemma(self, form, vocab):
        """原形。規則変化は、原形の候補が vocab にあるときだけまとめる（誤ってまとめないため）。"""
        if " " in form:
            return form  # 単語の組み合わせは、登録した形のまま扱う
        if form in self.forms:
            return self.forms[form]
        return next((c for c in self.candidates(form) if c in vocab), form)


def tally(words):
    """語彙力の内訳: (単語, 組み合わせ)。ランクと目標は単語の数で決めたものなので、単語だけと比べる。"""
    n = [0, 0]
    for lem, w in words.items():
        n[" " in lem] += WEIGHT[w["status"]]
    return tuple(n)


def phrase_name(s):
    """単語の組み合わせの書き方をそろえる。「〜」は、間に入る 1〜4 語（get 〜 done など）。"""
    return " ".join(re.sub("[~～〜]", " 〜 ", s.lower().replace("’", "'")).split())


class Store:
    def __init__(self, code, data=None):
        self.dir = Path(data or ROOT / "data") / code
        self.texts_dir = self.dir / "texts"
        self.settings_path = self.dir / "settings.json"
        self.settings = {"lemmas": {}, "names": []}
        if self.settings_path.exists():
            self.settings = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.texts = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.texts_dir.glob("*.json"))]
        self.code = code
        self.reload_lang()

    def reload_lang(self):
        self.lang = Lang(self.code, self.settings["lemmas"], self.settings["names"])

    @staticmethod
    def _write(path, obj):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def save_text(self, t):
        self._write(self.texts_dir / f"{t['id']:04d}.json", t)

    def save_settings(self):
        self._write(self.settings_path, self.settings)

    def get(self, n):
        for t in self.texts:
            if t["id"] == n:
                return t
        sys.exit(f"英文 #{n} はありません")

    def vocab(self, extra=()):
        """原形の判定に使う、既知の語形の集合。"""
        v = set(extra) | set(self.lang.forms.values())
        for t in self.texts:
            v.update(self.lang.tokens(t["text"]))
        return v

    def units(self, t):
        """英文 t で管理するもの: 単語と、その英文に付けた単語の組み合わせ。"""
        return list(dict.fromkeys(self.lang.tokens(t["text"]) + t.get("phrases", [])))

    def has_phrase(self, phrase, text):
        """text に、その組み合わせが（活用のちがいも含めて）並んでいるか。意味が同じかは分からない。"""
        toks, vocab = self.lang.tokens(text), self.vocab(self.lang.tokens(text))
        lem = lambda w: self.lang.lemma(w, vocab)
        parts = phrase.split()

        def match(i, k):
            if k == len(parts):
                return True
            if parts[k] == "〜":
                return any(match(i + n, k + 1) for n in range(1, 5) if i + n <= len(toks))
            return i < len(toks) and lem(toks[i]) == lem(parts[k]) and match(i + 1, k + 1)
        return any(match(i, 0) for i in range(len(toks)))

    def attach(self, t, phrase):
        """英文に組み合わせを付ける。"""
        if " " not in phrase:
            sys.exit(f"組み合わせは2語以上で指定: {phrase}")
        if not self.has_phrase(phrase, t["text"]):
            sys.exit(f"#{t['id']} に無い組み合わせです: {phrase}")
        if phrase not in t.setdefault("phrases", []):
            t["phrases"].append(phrase)

    def words(self, upto=None):
        """読み終えた英文から、原形 -> {status, forms, texts, open} を計算する。

        upto (日付の文字列) を渡すと、その日の終わりの状態を計算する（それより後の読了・解消は無いものとする）。
        """
        vocab, words = self.vocab(), {}
        for t in (t for t in self.texts if t["read"] and (upto is None or t["read"] <= upto)):
            marks = t["marks"]
            for form in self.units(t):
                lem = self.lang.lemma(form, vocab)
                w = words.setdefault(lem, {"forms": [], "texts": [], "open": [], "ok_seen": False,
                                         "misses": [], "ok_since": 0})
                if form not in w["forms"]:
                    w["forms"].append(form)
                if t["id"] not in w["texts"]:
                    w["texts"].append(t["id"])
                mine = [m for m in marks if m["form"] == form]
                # 間違いの履歴。OK に戻っても消さない。
                w["misses"] += [{**m, "text": t["id"], "date": t["read"]} for m in mine]
                # 申告なしで読めた語形は、前の英文での「語」「語形」の申告を解消する。
                # 「意味」の申告は、同じ意味で出たか機械では分からないので resolve で解消する。
                if not mine:
                    w["open"] = [m for m in w["open"]
                                 if m["kind"] == "sense" or m["text"] == t["id"] or m["form"] != form]
                    w["ok_seen"] = True
                for m in mine:
                    if m["kind"] != "word":
                        w["ok_seen"] = True  # 語そのものは知っている
                    if not m.get("resolved") or (upto is not None and m["resolved"] > upto):
                        w["open"].append({**m, "text": t["id"]})
        for w in words.values():
            if w["misses"]:
                last = w["misses"][-1]["text"]
                w["ok_since"] = sum(n > last for n in w["texts"])
            w["status"] = OK if not w["open"] else PARTIAL if w["ok_seen"] else UNKNOWN
        return words

    def score(self, upto=None):
        return sum(tally(self.words(upto)))

    def gain(self, today=None):
        """今日増えた語彙力と、今日読んだ本数。申告の訂正 (--redo) は、前の日の分にもさかのぼって効く。"""
        today = today or today_()
        before = self.score((today - timedelta(1)).isoformat())
        return self.score(today.isoformat()) - before, sum(t["read"] == today.isoformat() for t in self.texts)

    def check(self, text):
        """text のうち、まだ使えない語形 -> 理由。"""
        words, toks = self.words(), self.lang.tokens(text)
        vocab, bad = self.vocab(toks), {}
        for form in dict.fromkeys(toks):
            w = words.get(self.lang.lemma(form, vocab))
            if not w:
                bad[form] = "未登場"
            elif w["status"] == UNKNOWN:
                bad[form] = UNKNOWN
            elif any(m["form"] == form and m["kind"] != "sense" for m in w["open"]):
                bad[form] = "この語形は未習得"
        return bad

    def open_senses(self, text):
        """text に出る単語のうち、まだ知らない意味があるもの -> その申告。"""
        words, toks = self.words(), self.lang.tokens(text)
        vocab, out = self.vocab(toks), {}
        for form in dict.fromkeys(toks):
            w = words.get(self.lang.lemma(form, vocab))
            senses = [m for m in w["open"] if m["kind"] == "sense"] if w else []
            if senses:
                out[form] = senses
        for form, w in words.items():
            if " " in form and w["open"] and self.has_phrase(form, text):
                out[form] = w["open"]
        return out


def ago(day, today=None):
    n = ((today or today_()) - date.fromisoformat(day)).days
    if n < 1:
        return "今日"
    if n < 30:
        return f"{n}日前"
    return f"約{n // 30}か月前" if n < 365 else f"約{n // 365}年前"


def pace(milestones, score, today=None):
    """目標のペースとの比較: (今日の予定語数, 次の節目, 次の節目までに必要な1日あたりの語数)。"""
    today = today or today_()
    ms = [(date.fromisoformat(m["date"]), m["words"]) for m in milestones]
    if today < ms[0][0]:
        today = ms[0][0]
    for (d0, w0), (d1, w1) in zip(ms, ms[1:]):
        if today < d1:
            plan = w0 + (w1 - w0) * (today - d0).days / (d1 - d0).days
            return plan, (d1, w1), max(0, w1 - score) / (d1 - today).days
    return ms[-1][1], None, 0


REST_EVERY = 7  # 休んでも途切れないのは、この日数に1日まで


def streak(days, today=None):
    """連続日数: (読んだ日数, 今日読んだか, 次に休める日)。休んだ日は日数に足さない。"""
    today = today or today_()
    days = {date.fromisoformat(d) for d in days}
    done, n, rests = today in days, 0, []
    d = today if done else today - timedelta(1)  # 今日はまだ終わっていないので、休みに数えない
    while days and d >= min(days):
        if d in days:
            n += 1
        elif rests and (rests[-1] - d).days < REST_EVERY:
            break
        else:
            rests.append(d)
        d -= timedelta(1)
    free = today + timedelta(1) if done else today
    if n and rests:
        free = max(free, rests[0] + timedelta(REST_EVERY))
    return n, done, free


def streak_of(st):
    return streak(t["read"] for t in st.texts if t["read"])


def streak_line(st):
    n, done, free = streak_of(st)
    if not n:
        return "連続: 今日読めば 1 日目"
    return f"連続: {n} 日" + ("（今日は達成）" if done else f"（今日読めば {n + 1} 日）") + f" / 次に休める日: {free}"


def history(st, form, before=None):
    """その単語に出会った英文を古い順に返す: (英文, 出てきた語形, そのときの申告)。"""
    vocab = st.vocab([form])
    lem, out = st.lang.lemma(form, vocab), []
    for t in st.texts:
        if not t["read"] or t["id"] == before:
            continue
        forms = [f for f in st.units(t) if st.lang.lemma(f, vocab) == lem]
        if forms:
            out.append((t, forms, [m for m in t["marks"] if m["form"] in forms]))
    return lem, out


def print_history(lem, hist):
    missed = sum(bool(marks) for _, _, marks in hist)
    print(f"{lem}: これまでに {len(hist)} 本で出会い、{missed} 本で分からなかった")
    for t, forms, marks in hist:
        print(f"  {ago(t['read'])}（{t['read']}） #{t['id']} {'/'.join(forms)} {'分からなかった' if marks else '読めた'}: {t['text']}")
        for m in marks:
            print(f"    [{m['kind']}] {m['note']}".rstrip())


def parse_mark(s, kind):
    form, _, note = s.partition("=")
    form = form.strip().lower()
    return {"form": phrase_name(form) if " " in form else form, "kind": kind, "note": note.strip()}


def check_remote(folder):
    """学習記録を git で持ち歩くとき、手元が古いまま追加して番号がぶつかるのを防ぐ。"""
    records = str(folder.absolute() / "texts")
    while not folder.exists():
        folder = folder.parent

    def git(*args, timeout=10):
        try:
            r = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, timeout=timeout,
                               stdin=subprocess.DEVNULL, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        except (OSError, subprocess.TimeoutExpired):
            return None
        return r.stdout.strip() if r.returncode == 0 else None

    # git で管理していない・記録を git に入れていない・送り先が無いなら、ぶつからない
    if git("rev-parse", "--git-dir") is None or git("check-ignore", records + "/0001.json") is not None or not git("remote"):
        return
    if git("fetch", "--quiet", timeout=20) is None:
        print("注意: GitHub の記録が新しいかどうか、確かめられませんでした")
    behind = git("rev-list", "--count", "HEAD..@{upstream}")
    if behind and behind != "0":
        sys.exit("GitHub のほうに新しい記録があります。追加せずに止めました。先に git pull --ff-only をしてください")
    if git("log", "--oneline", "--remotes", "--not", "HEAD", "--", records):
        print("注意: 手元に無い記録が、GitHub の別のブランチにあるかもしれません（git log --remotes --not HEAD で見る）")


def cmd_add(st, a):
    text = (sys.stdin.read() if a.text == "-" else a.text).strip()
    if not text:
        sys.exit("英文が空です")
    check_remote(st.dir)
    for s in a.lemma:
        form, _, base = s.partition("=")
        if not base:
            sys.exit(f"--lemma は 語形=原形 で指定: {s}")
        st.settings["lemmas"][form.lower()] = base.lower()
    st.settings["names"] = sorted(set(st.settings["names"]) | set(a.name))
    if a.lemma or a.name:
        st.save_settings()
        st.reload_lang()
    t = {"id": max((x["id"] for x in st.texts), default=0) + 1, "title": a.title, "source": a.source,
         "added": today_().isoformat(), "read": None, "text": text, "marks": []}
    words = st.words()
    st.texts.append(t)
    st.save_text(t)
    vocab, toks = st.vocab(), list(dict.fromkeys(st.lang.tokens(text)))
    new = dict.fromkeys(l for l in (st.lang.lemma(f, vocab) for f in toks) if l not in words)
    print(f"#{t['id']} を追加（未読）。新しい単語 {len(new)}: {', '.join(new)}")
    doubt = [f for f in toks if st.lang.lemma(f, vocab) == f and st.lang.candidates(f)]
    if doubt:
        print(f"原形を確認: {', '.join(doubt)}（変化形なら lemma コマンドで 語形=原形 を登録）")
    for p in dict.fromkeys(p for x in st.texts for p in x.get("phrases", [])):
        if st.has_phrase(p, text):
            print(f"前に登録した組み合わせ: {p}（同じ意味で使われていれば phrase {t['id']} '{p}' で付ける）")


def cmd_phrase(st, a):
    t = st.get(a.id)
    for p in map(phrase_name, a.phrases):
        if not a.remove:
            st.attach(t, p)
        elif p not in t.get("phrases", []):
            sys.exit(f"#{a.id} に付いていない組み合わせです: {p}")
        else:
            t["phrases"].remove(p)
            t["marks"] = [m for m in t["marks"] if m["form"] != p]
    st.save_text(t)
    print(f"#{a.id} の組み合わせ: {', '.join(t['phrases']) or 'なし'}")


def cmd_lemma(st, a):
    for s in a.pairs:
        form, _, base = s.partition("=")
        if not base:
            sys.exit(f"語形=原形 で指定: {s}")
        st.settings["lemmas"][form.lower()] = base.lower()
    st.save_settings()
    print("登録しました")


def cmd_done(st, a):
    t = st.get(a.id)
    if t["read"] and not a.redo:
        sys.exit(f"#{a.id} は読了済みです。やり直すと前の申告が消えます（訂正なら --redo）")
    marks = ([parse_mark(s, "word") for s in a.unknown] + [parse_mark(s, "form") for s in a.form]
             + [parse_mark(s, "sense") for s in a.sense])
    for m in marks:
        if " " in m["form"]:
            st.attach(t, m["form"])
    toks = set(st.units(t))
    missing = [m["form"] for m in marks if m["form"] not in toks]
    if missing:
        sys.exit(f"#{a.id} に無い語形です（英文中の形で指定）: {', '.join(missing)}")
    # 訂正 (--redo) では読んだ日を変えない。変えると連続日数が狂う。
    t["marks"], t["read"] = marks, t["read"] or today_().isoformat()
    st.save_text(t)
    print(f"#{a.id} を読了。申告 {len(marks)} 件")
    for form in dict.fromkeys(m["form"] for m in marks):
        lem, hist = history(st, form, before=a.id)
        if hist:
            print_history(lem, hist)
    cmd_stats(st, a)


def cmd_resolve(st, a):
    hits = [m for m in st.get(a.id)["marks"] if m["form"] in (a.form.lower(), phrase_name(a.form))]
    if not hits:
        sys.exit(f"#{a.id} に {a.form} の申告はありません")
    for m in hits:
        m["resolved"] = today_().isoformat()
    st.save_text(st.get(a.id))
    print(f"#{a.id} の {a.form} を解消しました")


def cmd_check(st, a):
    text = sys.stdin.read() if a.text == "-" else a.text
    bad, senses = st.check(text), st.open_senses(text)
    for form, why in bad.items():
        print(f"{form}: {why}")
    for form, marks in senses.items():
        for m in marks:
            print(f"注意 {form}: この意味はまだです（#{m['text']}）: {m['note']}")
    if bad:
        sys.exit(1)
    print("単語は習得済みのものだけです。「注意」の意味で使っていないか確かめてください" if senses
          else "OK: 習得済みの単語だけで書けています")


def cmd_stats(st, a):
    words, ranks = st.words(), st.lang.cfg["ranks"]
    n = {s: sum(w["status"] == s for w in words.values()) for s in WEIGHT}
    single, phrases = tally(words)
    i = max(i for i, r in enumerate(ranks) if single >= r["min"])
    read = sum(bool(t["read"]) for t in st.texts)
    print(f"読んだ英文: {read} 本 / 語彙力: {single + phrases:g}（単語 {single:g}・組み合わせ {phrases:g}） / 状態: OK {n[OK]}・部分的 {n[PARTIAL]}・未習得 {n[UNKNOWN]}")
    g, n_today = st.gain()
    print(f"今日: {g:+g}（読んだ英文 {n_today} 本）")
    print(streak_line(st))
    print(f"ランク: {ranks[i]['name']}（TOEIC の目安: {ranks[i]['toeic']}）", end="")
    print(f" 次の「{ranks[i+1]['name']}」まで {ranks[i+1]['min'] - single:g}" if i + 1 < len(ranks) else "")
    goal = st.settings.get("goal")
    if goal:
        plan, nxt, need = pace(goal["milestones"], single)
        diff = single - plan
        print(f"目標: {goal['name']} / 単語は今日の予定 {plan:.0f} に対して {diff:+.0f}")
        if nxt:
            print(f"次の節目: {nxt[0]} に単語 {nxt[1]}（1日あたり {need:.1f}）")


def cmd_words(st, a):
    for lem, w in sorted(st.words().items()):
        if a.open and w["status"] == OK:
            continue
        refs = ",".join(f"#{n}" for n in w["texts"])
        why = "; ".join(f"#{m['text']} {m['form']}[{m['kind']}] {m['note']}".rstrip() for m in w["open"])
        print(f"{w['status']}\t{lem}\t{'/'.join(w['forms'])}\t{refs}\t{why}".rstrip())


def cmd_history(st, a):
    for form in a.forms:
        lem, hist = history(st, form.lower())
        if hist:
            print_history(lem, hist)
        else:
            print(f"{lem}: 初めて出会う単語です")


def cmd_misses(st, a):
    """一度でも間違えた単語。間違いが多く、その後に読めた回数が少ないものから並べる。"""
    words = [(l, w) for l, w in st.words().items() if w["misses"]]
    for lem, w in sorted(words, key=lambda x: (x[1]["ok_since"], -len(x[1]["misses"]), x[0])):
        print(f"{lem}\t間違い {len(w['misses'])} 回\tその後に読めた英文 {w['ok_since']} 本\t今: {w['status']}")
        for m in w["misses"]:
            print(f"  {m['date']} #{m['text']} {m['form']}[{m['kind']}] {m['note']}".rstrip())
    if not words:
        print("間違えた単語はまだありません")


def write_page(st):
    """読書用ページ (page.html) を記録から作り直す。学習の中身が入るので data/ の外には書かない。"""
    words, ranks = st.words(), st.lang.cfg["ranks"]
    single, phrases = tally(words)
    data = {"lang": st.code, "langName": st.lang.cfg["name"], "today": today_().isoformat(), "score": single + phrases,
            "single": single, "phrases": phrases,
            "read": sum(bool(t["read"]) for t in st.texts),
            "rank": [r for r in ranks if single >= r["min"]][-1]["name"], "goal": None, "texts": st.texts,
            "days": sorted({t["read"] for t in st.texts if t["read"]}), "restEvery": REST_EVERY,
            "gain": dict(zip(("words", "texts"), st.gain())),
            "words": [{"lemma": l, **{k: w[k] for k in ("status", "forms", "texts", "misses", "ok_since")}}
                      for l, w in sorted(words.items())]}
    goal = st.settings.get("goal")
    if goal:
        plan, nxt, _ = pace(goal["milestones"], single)
        data["goal"] = {"diff": single - plan, "next": nxt and [nxt[0].isoformat(), nxt[1]]}
    js = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    html = (ROOT / "page_template.html").read_text(encoding="utf-8").replace("/*DATA*/null", js, 1)
    path = st.dir / "page.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return path


def cmd_page(st, a):
    print(write_page(st))


def cmd_texts(st, a):
    for t in st.texts:
        print(f"#{t['id']} [{'読了 ' + t['read'] if t['read'] else '未読'}] {t['title']}（{t['source']}）\n  {t['text']}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--lang", default="en")
    p.add_argument("--data", help="データの置き場所（既定: data/）")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("add", help="英文を追加（- で標準入力）")
    s.add_argument("text")
    s.add_argument("--title", required=True)
    s.add_argument("--source", required=True, help="出典")
    s.add_argument("--lemma", action="append", default=[], help="語形=原形")
    s.add_argument("--name", action="append", default=[], help="数えない固有名詞")
    s = sub.add_parser("lemma", help="語形=原形 を登録")
    s.add_argument("pairs", nargs="+")
    s = sub.add_parser("phrase", help="1語ずつでは管理できない単語の組み合わせを、英文に付ける（so that、get 〜 done など）")
    s.add_argument("id", type=int)
    s.add_argument("phrases", nargs="+")
    s.add_argument("--remove", action="store_true", help="外す（その申告も消える）")
    s = sub.add_parser("done", help="読了にする。申告の無い単語は OK になる")
    s.add_argument("id", type=int)
    s.add_argument("--unknown", action="append", default=[], help="分からない語（語形=メモ）。'so that=メモ' のように組み合わせも書ける")
    s.add_argument("--form", action="append", default=[], help="語は知っているが、この語形が分からない")
    s.add_argument("--sense", action="append", default=[], help="語は知っているが、この意味を知らない")
    s.add_argument("--redo", action="store_true", help="読了済みの申告を上書きして訂正する")
    s = sub.add_parser("resolve", help="申告を解消する")
    s.add_argument("id", type=int)
    s.add_argument("form")
    s = sub.add_parser("check", help="習得済みの単語だけで書けているか検査（- で標準入力）")
    s.add_argument("text")
    sub.add_parser("stats", help="進み具合")
    s = sub.add_parser("words", help="単語リスト")
    s.add_argument("--open", action="store_true", help="OK 以外だけ")
    s = sub.add_parser("history", help="その単語に、いつ・どの英文で出会い、分かったか")
    s.add_argument("forms", nargs="+")
    sub.add_parser("misses", help="間違えた単語の履歴（OK に戻っても残る）")
    sub.add_parser("texts", help="英文の一覧")
    sub.add_parser("page", help="読書用ページを作り直す（add・done・resolve・lemma・phrase では自動）")
    a = p.parse_args(argv)
    globals()[f"cmd_{a.cmd}"](Store(a.lang, a.data), a)
    if a.cmd in ("add", "done", "resolve", "lemma", "phrase"):
        write_page(Store(a.lang, a.data))


if __name__ == "__main__":
    main()
