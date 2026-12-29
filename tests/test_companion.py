import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import companion as c
from datetime import date


class T(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name

    def run_(self, *args):
        with redirect_stdout(StringIO()) as o:
            c.main(["--data", self.d, *args])
        return o.getvalue()

    def read(self, text, *marks):
        self.run_("add", text, "--title", "t", "--source", "s")
        self.run_("done", str(len(c.Store("en", self.d).texts)), *marks)

    def status(self, w):
        return c.Store("en", self.d).words()[w]["status"]

    def test_unmarked_is_ok_and_unread_not_counted(self):
        self.run_("add", "Mind the gap.", "--title", "t", "--source", "s")
        self.assertEqual(c.Store("en", self.d).words(), {})
        self.run_("done", "1", "--unknown", "gap=すき間")
        self.assertEqual([self.status(w) for w in ("mind", "the", "gap")], [c.OK, c.OK, c.UNKNOWN])

    def test_unknown_resolved_by_later_text(self):
        self.read("Mind the gap.", "--unknown", "gap")
        self.read("The gap is big.")
        self.assertEqual(self.status("gap"), c.OK)

    def test_miss_history_survives(self):
        self.read("Mind the gap.", "--unknown", "gap=すき間")
        self.read("The gap is big.")
        w = c.Store("en", self.d).words()["gap"]
        self.assertEqual((w["status"], len(w["misses"]), w["ok_since"]), (c.OK, 1, 1))
        with self.assertRaises(SystemExit):
            self.run_("done", "1")
        self.read("A gap.", "--unknown", "gap")
        w = c.Store("en", self.d).words()["gap"]
        self.assertEqual((len(w["misses"]), w["ok_since"]), (2, 0))
        self.assertIn("間違い 2 回", self.run_("misses"))

    def test_history_recalls_earlier_text(self):
        self.read("Mind the gap.", "--unknown", "gap=すき間")
        self.read("The gap is big.")
        out = self.run_("history", "gaps", "cat")
        self.assertIn("2 本で出会い、1 本で分からなかった", out)
        self.assertIn("分からなかった: Mind the gap.", out)
        self.assertIn("読めた: The gap is big.", out)
        self.assertIn("cat: 初めて", out)
        self.run_("add", "Two gaps.", "--title", "t", "--source", "s")
        self.assertIn("分からなかった: Mind the gap.", self.run_("done", "3", "--unknown", "gaps"))

    def test_pace(self):
        ms = [{"date": "2027-01-01", "words": 0}, {"date": "2027-01-11", "words": 100},
              {"date": "2027-01-21", "words": 300}]
        d = c.date
        self.assertEqual(c.pace(ms, 40, d(2027, 1, 6)), (50, (d(2027, 1, 11), 100), 12))
        self.assertEqual(c.pace(ms, 100, d(2027, 1, 11)), (100, (d(2027, 1, 21), 300), 20))
        self.assertEqual(c.pace(ms, 0, d(2026, 1, 1))[0], 0)
        self.assertEqual(c.pace(ms, 0, d(2027, 2, 1)), (300, None, 0))

    def test_ago(self):
        d = c.date(2026, 12, 13)
        self.assertEqual([c.ago(x, d) for x in ("2026-12-13", "2026-12-10", "2026-09-10", "2025-01-01")],
                         ["今日", "3日前", "約3か月前", "約1年前"])

    def test_inflections_are_one_word(self):
        self.read("I go. He went. She goes. Two cats and a cat. They stopped. Stop!")
        w = c.Store("en", self.d).words()
        self.assertEqual(w["go"]["forms"], ["go", "went", "goes"])
        self.assertIn("cats", w["cat"]["forms"])
        self.assertIn("stopped", w["stop"]["forms"])

    def test_form_mark_is_partial_until_that_form_is_read(self):
        self.read("I go.")
        self.read("I went.", "--form", "went")
        self.assertEqual(self.status("go"), c.PARTIAL)
        self.read("You go.")
        self.assertEqual(self.status("go"), c.PARTIAL)
        self.assertIn("went", c.Store("en", self.d).check("You went."))
        self.assertEqual(c.Store("en", self.d).check("You go."), {})
        self.read("You went.")
        self.assertEqual(self.status("go"), c.OK)

    def test_sense_mark_needs_resolve(self):
        self.read("Mind the gap.", "--sense", "mind=気をつける")
        self.read("My mind is open.")
        self.assertEqual(self.status("mind"), c.PARTIAL)
        self.run_("resolve", "1", "mind")
        self.assertEqual(self.status("mind"), c.OK)

    def test_check(self):
        self.read("It is not good. I do.")
        self.assertEqual(c.Store("en", self.d).check("It isn't good. I don't."), {})
        self.assertEqual(c.Store("en", self.d).check("It is bad."), {"bad": "未登場"})

    def test_phrase_is_managed_apart_from_its_words(self):
        self.read("I run so that I am fit.", "--unknown", "so that=〜するように")
        self.assertEqual([self.status(w) for w in ("so", "that", "so that")], [c.OK, c.OK, c.UNKNOWN])
        self.assertIn("注意 so that", self.run_("check", "I run so that I am fit."))
        # 似た並びでも、付けるまでは読めたことにしない
        out = self.run_("add", "Eat so that you grow.", "--title", "t", "--source", "s")
        self.assertIn("前に登録した組み合わせ: so that", out)
        self.run_("done", "2")
        self.assertEqual(self.status("so that"), c.UNKNOWN)
        self.run_("phrase", "2", "so that")
        self.assertEqual(self.status("so that"), c.OK)
        self.assertIn("2 本で出会い、1 本で分からなかった", self.run_("history", "so that"))
        self.run_("phrase", "2", "so that", "--remove")
        self.assertEqual(self.status("so that"), c.UNKNOWN)

    def test_phrases_are_tallied_apart(self):
        self.read("I run so that I win.", "--unknown", "win")
        self.run_("phrase", "1", "so that")
        self.assertEqual(c.tally(c.Store("en", self.d).words()), (4, 1))
        self.assertIn("語彙力: 5（単語 4・組み合わせ 1）", self.run_("stats"))

    def test_phrase_with_gap_and_inflection(self):
        self.read("She got the work done.", "--unknown", "get ~ done=片づける")
        self.assertEqual(self.status("get 〜 done"), c.UNKNOWN)
        with self.assertRaises(SystemExit):
            self.run_("phrase", "1", "look for")
        with self.assertRaises(SystemExit):
            self.run_("phrase", "1", "work")

    def test_check_warns_about_open_sense(self):
        self.read("Keep clear.", "--sense", "clear=空けておく")
        self.assertIn("注意 clear: この意味はまだです（#1）: 空けておく", self.run_("check", "Keep clear."))
        self.assertNotIn("注意", self.run_("check", "Keep."))
        self.run_("resolve", "1", "clear")
        self.assertNotIn("注意", self.run_("check", "Keep clear."))

    def test_false_lemmas_and_contractions(self):
        self.read("A new even hi. News, evening, his, as, Tom's.")
        w = c.Store("en", self.d).words()
        for x in ("news", "evening", "his", "as", "tom"):
            self.assertIn(x, w)

    def test_ordinal_suffix_is_not_a_word(self):
        self.assertEqual(c.Lang("en").tokens("The 21st floor, a 10-year plan."), ["the", "floor", "a", "year", "plan"])

    def test_page_is_rebuilt_and_escaped(self):
        self.read("Mind the </script> gap.", "--unknown", "gap=すき間")
        html = (Path(self.d) / "en" / "page.html").read_text(encoding="utf-8")
        self.assertNotIn("/*DATA*/", html)
        self.assertIn("すき間", html)
        self.assertEqual(html.count("</script>"), 1)

    def test_mark_must_be_in_text(self):
        self.run_("add", "Mind the gap.", "--title", "t", "--source", "s")
        with self.assertRaises(SystemExit):
            self.run_("done", "1", "--unknown", "cat")

    def streak(self, today, *days):
        n, done, free = c.streak([f"2026-01-{d:02d}" for d in days], date(2026, 1, today))
        return n, done, free.day

    def test_streak(self):
        self.assertEqual(self.streak(3, 1, 2, 3, 3), (3, True, 4))
        self.assertEqual(self.streak(4, 1, 2, 3), (3, False, 4))  # 今日がまだでも途切れない
        self.assertEqual(self.streak(5, 1, 2, 3), (3, False, 11))  # 昨日休んだ。次は7日後
        self.assertEqual(self.streak(6, 1, 2, 3)[0], 0)  # 2日続けて休むと途切れる
        self.assertEqual(self.streak(5, 1, 2, 4, 5), (4, True, 10))  # 休んだ日は足さない
        self.assertEqual(self.streak(6, 1, 2, 4, 6)[0], 2)  # 7日以内に2回休むと途切れる
        self.assertEqual(self.streak(11, 1, 2, 4, 5, 6, 7, 8, 9, 11)[0], 9)  # 7日空けば休める
        self.assertEqual(c.streak([])[0], 0)

    def test_gain_counts_only_today(self):
        self.read("Mind the gap.")
        self.read("Keep off the grass.", "--unknown", "grass")
        st = c.Store("en", self.d)
        st.texts[0]["read"] = "2026-01-01"
        st.save_text(st.texts[0])
        st = c.Store("en", self.d)
        # 昨日までは mind・the・gap。今日は keep・off が増え、grass は未習得
        self.assertEqual(st.gain(date(2026, 1, 2)), (0, 0))
        st.texts[1]["read"] = "2026-01-02"
        self.assertEqual(st.gain(date(2026, 1, 2)), (2, 1))

    def test_gain_counts_resolve_on_its_day(self):
        self.read("Mind the gap.", "--sense", "gap")
        st = c.Store("en", self.d)
        st.texts[0]["read"] = "2026-01-01"
        st.texts[0]["marks"][0]["resolved"] = "2026-01-02"
        self.assertEqual(st.score("2026-01-01"), 2.5)
        self.assertEqual(st.gain(date(2026, 1, 2)), (0.5, 0))

    def test_redo_keeps_read_date(self):
        self.read("Mind the gap.")
        st = c.Store("en", self.d)
        st.texts[0]["read"] = "2026-01-01"
        st.save_text(st.texts[0])
        self.run_("done", "1", "--redo", "--unknown", "gap")
        self.assertEqual(c.Store("en", self.d).texts[0]["read"], "2026-01-01")


class Remote(unittest.TestCase):
    """手元 (here) と外出先 (away) が、同じリモートを使う。"""

    def git(self, where, *args):
        subprocess.run(["git", "-C", str(self.tmp / where), "-c", "user.name=t", "-c", "user.email=t@example.com",
                        "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args], check=True, capture_output=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.git(".", "init", "-q", "--bare", "-b", "main", "hub")
        self.git(".", "clone", "-q", "hub", "here")
        self.git("here", "checkout", "-q", "-B", "main")
        self.add("here")
        self.save("here", "main")
        self.git("here", "branch", "-q", "--set-upstream-to=origin/main")
        self.git(".", "clone", "-q", "hub", "away")

    def add(self, where):
        with redirect_stdout(StringIO()) as o:
            c.main(["--data", str(self.tmp / where / "data"), "add", "Mind the gap.", "--title", "t", "--source", "s"])
        return o.getvalue()

    def save(self, where, branch):
        self.git(where, "add", "-A")
        self.git(where, "commit", "-q", "-m", "x")
        self.git(where, "push", "-q", "origin", "HEAD:" + branch)

    def count(self):
        return len(list((self.tmp / "here/data/en/texts").iterdir()))

    def test_add_stops_when_behind(self):
        self.add("away")
        self.save("away", "main")
        with self.assertRaises(SystemExit):
            self.add("here")
        self.assertEqual(self.count(), 1)  # 止めたときは、何も書かない
        self.git("here", "pull", "-q", "--ff-only")
        self.assertIn("#3", self.add("here"))

    def test_add_warns_about_other_branch(self):
        self.assertNotIn("注意", self.add("away"))
        self.save("away", "trip")
        self.assertIn("別のブランチ", self.add("here"))

    def test_add_goes_on_when_offline(self):
        (self.tmp / "hub").rename(self.tmp / "gone")
        self.assertIn("確かめられません", self.add("here"))
        self.assertEqual(self.count(), 2)

    def test_ignored_records_are_not_checked(self):
        self.add("away")
        self.save("away", "main")
        (self.tmp / "here/.gitignore").write_text("other/\n", encoding="utf-8")
        with redirect_stdout(StringIO()):
            c.main(["--data", str(self.tmp / "here/other"), "add", "Mind the gap.", "--title", "t", "--source", "s"])


if __name__ == "__main__":
    unittest.main()
