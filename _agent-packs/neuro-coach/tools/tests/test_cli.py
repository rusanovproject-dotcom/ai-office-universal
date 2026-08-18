"""Тесты скриптов как их зовёт коуч: checkin.py, report.py, doctor.py.

Скрипты пишут данные человека — проверяем не «код красивый», а следы на диске.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]


def run(script, *args, root=None, me=None, now=None, stdin=None):
    """Запуск скрипта как его зовёт коуч.

    Окружение собирается ЯВНО, а не наследуется: у владельца пака COACH_ME указывает на его
    живое личное дерево, и унаследованная переменная заставила бы тесты писать туда. Тест,
    способный тронуть чужие данные, — это не тест.

    `root` — корень фундамента, `me` — корень личного. Тесты, которым важны только данные,
    передают один `root` и получают личное там же: разделение корней проверяется отдельно,
    в test_me_root.py, и незачем размазывать эту проверку по каждому тесту записи дня.
    """
    env = {k: v for k, v in os.environ.items()
           if k not in ("COACH_ROOT", "COACH_ME", "COACH_NOW", "COACH_TZ")}
    if root:
        env["COACH_ROOT"] = str(root)
        env["COACH_ME"] = str(me or root)
    elif me:
        env["COACH_ME"] = str(me)
    if now:
        env["COACH_NOW"] = now
    return subprocess.run(
        [sys.executable, str(TOOLS / script), *args],
        capture_output=True,
        text=True,
        env=env,
        input=stdin,
    )


class CheckinTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        (self.root / "tracking").mkdir()

    def tearDown(self):
        self.dir.cleanup()

    def rows(self, year=2026):
        path = self.root / "tracking" / f"metrics-{year}.jsonl"
        if not path.exists():
            return []
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]

    def test_night_check_writes_yesterday(self):
        res = run(
            "checkin.py",
            "--day-score", "8", "--energy", "6", "--stress", "4", "--focus", "7",
            "--check-done", "full", "--tasks-planned", "3", "--tasks-done", "2",
            root=self.root, now="2026-08-12T01:30:00",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["date"], "2026-08-11", "чек в 01:30 идёт во вчерашнюю дату")
        self.assertEqual(rows[0]["day_score"], 8)
        self.assertEqual(rows[0]["check_done"], "full")
        self.assertIn("charge", rows[0])

    def test_repeat_checkin_updates_same_row(self):
        run("checkin.py", "--day-score", "7", "--check-done", "min",
            root=self.root, now="2026-08-11T22:00:00")
        run("checkin.py", "--day-score", "8", "--check-done", "full", "--tasks-done", "2",
            root=self.root, now="2026-08-11T23:30:00")
        rows = self.rows()
        self.assertEqual(len(rows), 1, "повторный чек обновляет строку, а не плодит вторую")
        self.assertEqual(rows[0]["day_score"], 8)
        self.assertEqual(rows[0]["check_done"], "full")

    def test_morning_adds_sleep_without_erasing_evening(self):
        run("checkin.py", "--day-score", "7", "--energy", "6", "--check-done", "full",
            root=self.root, now="2026-08-11T23:00:00")
        run("checkin.py", "--date", "2026-08-11", "--sleep-h", "7", "--bedtime", "01:00", "--wake", "08:00",
            root=self.root, now="2026-08-12T09:00:00")
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["energy"], 6, "утро не снесло вечерние поля")
        self.assertEqual(rows[0]["sleep_h"], 7)
        self.assertEqual(rows[0]["bedtime"], "01:00")

    def test_blocker_written(self):
        run("checkin.py", "--day-score", "6", "--check-done", "full", "--blocker", "боялся звонить",
            root=self.root, now="2026-08-11T21:00:00")
        self.assertEqual(self.rows()[0]["blocker"], "боялся звонить")

    def test_bad_value_rejected_with_human_message(self):
        res = run("checkin.py", "--day-score", "15", root=self.root, now="2026-08-11T21:00:00")
        self.assertEqual(res.returncode, 2)
        self.assertIn("day_score", res.stderr)
        self.assertEqual(self.rows(), [], "битый ввод ничего не записал")

    def test_freeze_shortcut(self):
        res = run("checkin.py", "--freeze", root=self.root, now="2026-08-11T21:00:00")
        self.assertEqual(res.returncode, 0, res.stderr)
        row = self.rows()[0]
        self.assertEqual(row["day_type"], "freeze")
        self.assertEqual(row["check_done"], "none")

    def test_existing_duplicate_repaired_on_write(self):
        path = self.root / "tracking" / "metrics-2026.jsonl"
        path.write_text(
            '{"v":2,"date":"2026-08-11","day_score":6}\n{"v":2,"date":"2026-08-11","check_done":"full"}\n',
            encoding="utf-8",
        )
        res = run("checkin.py", "--date", "2026-08-11", "--focus", "7",
                  root=self.root, now="2026-08-11T21:00:00")
        self.assertEqual(res.returncode, 0, res.stderr)
        rows = self.rows()
        self.assertEqual(len(rows), 1, "дубль сведён, а не дописана третья строка")
        self.assertEqual(rows[0]["day_score"], 6)
        self.assertEqual(rows[0]["check_done"], "full")
        self.assertEqual(rows[0]["focus"], 7)

    def test_json_output_has_streak(self):
        run("checkin.py", "--day-score", "7", "--check-done", "full",
            root=self.root, now="2026-08-10T22:00:00")
        res = run("checkin.py", "--day-score", "8", "--check-done", "full", "--json",
                  root=self.root, now="2026-08-11T22:00:00")
        payload = json.loads(res.stdout)
        self.assertEqual(payload["date"], "2026-08-11")
        self.assertEqual(payload["streak"], 2)
        self.assertIn("charge", payload)

    def test_human_output_mentions_streak(self):
        res = run("checkin.py", "--day-score", "7", "--check-done", "full",
                  root=self.root, now="2026-08-11T22:00:00")
        self.assertIn("стрик", res.stdout.lower())


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        (self.root / "tracking").mkdir()

    def tearDown(self):
        self.dir.cleanup()

    def seed(self, spec):
        """spec: [(дата, day_score|None, check_done|day_type)]"""
        lines = []
        for day, score, kind in spec:
            row = {"v": 2, "date": day}
            if score is not None:
                row["day_score"] = score
            if kind in ("freeze", "rest"):
                row["day_type"] = kind
                row["check_done"] = "none" if kind == "freeze" else "min"
            else:
                row["day_type"] = "normal"
                row["check_done"] = kind
            lines.append(json.dumps(row, ensure_ascii=False))
        (self.root / "tracking" / "metrics-2026.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_full_report_has_seven_columns_and_streak(self):
        self.seed([("2026-08-10", 7, "full"), ("2026-08-11", 8, "full"), ("2026-08-12", 6, "full")])
        res = run("report.py", "--date", "2026-08-12", root=self.root, now="2026-08-12T22:00:00")
        self.assertEqual(res.returncode, 0, res.stderr)
        bar_line = [ln for ln in res.stdout.splitlines() if "неделя" in ln][0]
        cells = bar_line.split("│")[1] if "│" in bar_line else bar_line
        self.assertEqual(len([c for c in cells if c in "▁▂▃▄▅▆▇█ "]), 7, "семь столбиков пн→вс")
        self.assertIn("стрик", res.stdout.lower())
        self.assertIn("3", res.stdout)

    def test_gap_day_is_blank_not_zero(self):
        self.seed([("2026-08-10", 7, "full"), ("2026-08-12", 6, "full")])
        res = run("report.py", "--date", "2026-08-12", root=self.root, now="2026-08-12T22:00:00")
        payload = json.loads(run("report.py", "--date", "2026-08-12", "--json",
                                 root=self.root, now="2026-08-12T22:00:00").stdout)
        self.assertEqual(payload["week"]["cells"][1], " ", "пропуск — пробел, не ноль")
        self.assertNotIn("0/10", res.stdout)

    def test_first_day_has_no_average(self):
        self.seed([("2026-08-10", 8, "full")])
        payload = json.loads(run("report.py", "--date", "2026-08-10", "--json",
                                 root=self.root, now="2026-08-10T22:00:00").stdout)
        self.assertIsNone(payload["week"]["average"])
        text = run("report.py", "--date", "2026-08-10", root=self.root, now="2026-08-10T22:00:00").stdout
        self.assertNotIn("среднее", text, "на первом дне средней нет")

    def test_average_by_coverage_not_by_seven(self):
        self.seed([("2026-08-10", 8, "full"), ("2026-08-11", 6, "full")])
        payload = json.loads(run("report.py", "--date", "2026-08-11", "--json",
                                 root=self.root, now="2026-08-11T22:00:00").stdout)
        self.assertAlmostEqual(payload["week"]["average"], 7.0, places=2)
        self.assertEqual(payload["week"]["coverage"], 2)

    def test_report_uses_owner_layout(self):
        """Макет владельца: дата, оценка, фокус недели, четыре подписанных блока."""
        self.seed([("2026-08-11", 8, "full")])
        texts = json.dumps(
            {"focus_week": "дожать лендинг", "good": "сел за созвоны", "gap": "не дописал текст",
             "blocker": "залипал в телефоне", "tomorrow": "звоню в 10:00"}, ensure_ascii=False)
        out = run("report.py", "--date", "2026-08-11", "--texts", "-",
                  root=self.root, now="2026-08-11T22:00:00", stdin=texts).stdout
        for marker in ("Оценка дня:", "Недельный фокус:", "Что сделано", "Чего не хватило",
                       "ЗАТЫК", "Что одно завтра"):
            self.assertIn(marker, out, f"нет блока «{marker}»")
        self.assertLess(out.index("Оценка дня:"), out.index("Недельный фокус:"))
        self.assertLess(out.index("Что сделано"), out.index("Чего не хватило"))
        self.assertLess(out.index("Чего не хватило"), out.index("ЗАТЫК"))
        self.assertLess(out.index("ЗАТЫК"), out.index("Что одно завтра"))

    def test_texts_are_quoted_verbatim(self):
        self.seed([("2026-08-11", 8, "full")])
        texts = json.dumps(
            {
                "focus_week": "запустить агента",
                "good": "дожал презентацию",
                "gap": "не сел за созвоны",
                "blocker": "боялся звонить",
                "tomorrow": "позвоню в 10:00",
            },
            ensure_ascii=False,
        )
        res = run("report.py", "--date", "2026-08-11", "--texts", "-",
                  root=self.root, now="2026-08-11T22:00:00", stdin=texts)
        self.assertEqual(res.returncode, 0, res.stderr)
        for phrase in ("дожал презентацию", "боялся звонить", "позвоню в 10:00", "запустить агента"):
            self.assertIn(phrase, res.stdout)

    def test_missing_blocker_shows_dash_and_flag(self):
        self.seed([("2026-08-11", 8, "full")])
        texts = json.dumps({"good": "норм", "gap": "мало сна"}, ensure_ascii=False)
        res = run("report.py", "--date", "2026-08-11", "--texts", "-",
                  root=self.root, now="2026-08-11T22:00:00", stdin=texts)
        blocker_line = [ln for ln in res.stdout.splitlines() if "затык" in ln.lower()][0]
        self.assertIn("ЗАТЫК", res.stdout, "затык — отдельный блок отчёта")
        self.assertIn("не назван", res.stdout, "пропуск виден как дыра")
        self.assertNotIn("—", res.stdout, "длинных тире в речи коуча нет")
        payload = json.loads(
            run("report.py", "--date", "2026-08-11", "--texts", "-", "--json",
                root=self.root, now="2026-08-11T22:00:00", stdin=texts).stdout
        )
        self.assertTrue(payload["blocker_missing"], "коуч должен предложить «доберём затык»")

    def test_short_mode_is_folded(self):
        self.seed([("2026-08-11", 8, "min")])
        res = run("report.py", "--date", "2026-08-11", "--mode", "short",
                  root=self.root, now="2026-08-11T22:00:00")
        self.assertLessEqual(len([ln for ln in res.stdout.splitlines() if ln.strip()]), 3)
        self.assertIn("стрик", res.stdout.lower())
        self.assertNotIn("неделя", res.stdout)

    def test_auto_mode_folds_on_min_and_freeze(self):
        self.seed([("2026-08-11", 8, "min")])
        payload = json.loads(run("report.py", "--date", "2026-08-11", "--json",
                                 root=self.root, now="2026-08-11T22:00:00").stdout)
        self.assertEqual(payload["mode"], "short")
        self.seed([("2026-08-11", None, "freeze")])
        payload = json.loads(run("report.py", "--date", "2026-08-11", "--json",
                                 root=self.root, now="2026-08-11T22:00:00").stdout)
        self.assertEqual(payload["mode"], "freeze")

    def test_report_after_gap_reads_human(self):
        """После пропуска: стрик 1, прошлые дни пробелами, без 'сломано'."""
        self.seed([("2026-08-05", 7, "full"), ("2026-08-12", 6, "full")])
        res = run("report.py", "--date", "2026-08-12", root=self.root, now="2026-08-12T22:00:00")
        self.assertEqual(res.returncode, 0, res.stderr)
        payload = json.loads(run("report.py", "--date", "2026-08-12", "--json",
                                 root=self.root, now="2026-08-12T22:00:00").stdout)
        self.assertEqual(payload["streak"], 1)
        self.assertEqual(payload["week"]["coverage"], 1)
        self.assertIsNone(payload["week"]["average"])

    def test_missing_row_warns_coach_not_person(self):
        """Отчёт собран до записи чека — молча выдать день без цифр нельзя."""
        self.seed([("2026-08-10", 7, "full")])
        res = run("report.py", "--date", "2026-08-12", root=self.root, now="2026-08-12T22:00:00")
        self.assertIn("checkin.py", res.stderr, "предупреждение идёт коучу в stderr")
        self.assertNotIn("checkin.py", res.stdout, "человеку в отчёт технику не показываем")
        payload = json.loads(run("report.py", "--date", "2026-08-12", "--json",
                                 root=self.root, now="2026-08-12T22:00:00").stdout)
        self.assertTrue(payload["row_missing"])

    def test_freeze_line_reads_human(self):
        self.seed([("2026-08-10", 7, "full"), ("2026-08-11", None, "freeze")])
        res = run("report.py", "--date", "2026-08-11", root=self.root, now="2026-08-11T22:00:00")
        line = [ln for ln in res.stdout.splitlines() if ln.startswith("стрик")][0]
        self.assertTrue(line.startswith("стрик 1 день (сохранён)"), line)

    def test_streak_flag_prints_number_only(self):
        self.seed([("2026-08-11", 8, "full"), ("2026-08-12", 7, "full")])
        res = run("report.py", "--streak", root=self.root, now="2026-08-12T22:00:00")
        self.assertEqual(res.stdout.strip(), "2")

    def test_streak_matches_library(self):
        self.seed([("2026-08-09", 7, "full"), ("2026-08-10", 7, "freeze"), ("2026-08-11", 8, "full")])
        res = run("report.py", "--streak", root=self.root, now="2026-08-11T23:00:00")
        self.assertEqual(res.stdout.strip(), "2", "заморозка перешагивается, а не даёт +1")


class DoctorTest(unittest.TestCase):
    """Доктор смотрит в два корня: фундамент (разрешения, .gitignore) и личное (данные)."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.me = self.root / "me"
        (self.me / "tracking").mkdir(parents=True)
        (self.root / ".claude").mkdir()
        (self.root / ".claude" / "settings.json").write_text(
            json.dumps({"permissions": {"allow": ["Bash(python3 tools/checkin.py:*)",
                                                  "Bash(python3 tools/report.py:*)",
                                                  "Bash(python3 tools/doctor.py:*)"]}}),
            encoding="utf-8",
        )
        (self.root / ".gitignore").write_text("me/\n", encoding="utf-8")
        (self.me / "config.json").write_text('{"tz": "Europe/Moscow", "day_rollover": "05:00"}', encoding="utf-8")
        (self.me / "tracking" / "metrics-2026.jsonl").write_text(
            '{"v":2,"date":"2026-08-11","day_score":8,"check_done":"full","day_type":"normal"}\n',
            encoding="utf-8",
        )

    def tearDown(self):
        self.dir.cleanup()

    def doctor(self, *args, now=None):
        return run("doctor.py", *args, root=self.root, me=self.me, now=now)

    def test_healthy_setup_exits_zero(self):
        res = self.doctor(now="2026-08-12T10:00:00")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("стрик", res.stdout.lower())

    def test_missing_permissions_is_reported(self):
        (self.root / ".claude" / "settings.json").write_text('{"permissions": {"allow": []}}', encoding="utf-8")
        res = self.doctor(now="2026-08-12T10:00:00")
        self.assertEqual(res.returncode, 1)
        self.assertIn("разрешен", res.stdout.lower())

    def test_missing_gitignore_protection_is_reported(self):
        (self.root / ".gitignore").write_text("# пусто\n", encoding="utf-8")
        res = self.doctor(now="2026-08-12T10:00:00")
        self.assertEqual(res.returncode, 1)
        self.assertIn("gitignore", res.stdout.lower())

    def test_duplicates_detected_and_fixed(self):
        (self.me / "tracking" / "metrics-2026.jsonl").write_text(
            '{"v":2,"date":"2026-08-11","day_score":8,"check_done":"full"}\n'
            '{"v":2,"date":"2026-08-11","tasks_done":2}\n',
            encoding="utf-8",
        )
        res = self.doctor(now="2026-08-12T10:00:00")
        self.assertEqual(res.returncode, 1)
        self.assertIn("дубл", res.stdout.lower())

        fixed = self.doctor("--fix", now="2026-08-12T10:00:00")
        self.assertEqual(fixed.returncode, 0, fixed.stdout)
        rows = [
            json.loads(x)
            for x in (self.me / "tracking" / "metrics-2026.jsonl").read_text(encoding="utf-8").splitlines()
            if x.strip()
        ]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["tasks_done"], 2)

    def test_broken_line_detected(self):
        with (self.me / "tracking" / "metrics-2026.jsonl").open("a", encoding="utf-8") as fh:
            fh.write("{битая строка\n")
        res = self.doctor(now="2026-08-12T10:00:00")
        self.assertEqual(res.returncode, 1)
        self.assertIn("разобрал", res.stdout.lower())

    def test_yesterday_gap_is_told_not_screamed(self):
        res = self.doctor(now="2026-08-14T10:00:00")
        self.assertIn("2026-08-13", res.stdout, "говорит, что вчерашний день не закрыт")

    def test_hook_line_is_short_and_silent_when_closed(self):
        res = self.doctor("--hook", now="2026-08-11T23:00:00")
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stdout.strip(), "", "день закрыт — хук молчит")

        res2 = self.doctor("--hook", now="2026-08-13T10:00:00")
        self.assertEqual(res2.returncode, 0)
        self.assertIn("не закрыт", res2.stdout)
        self.assertLessEqual(len(res2.stdout.strip().splitlines()), 1, "хук — одна строка")


class MorningStreakTest(unittest.TestCase):
    """Живой сценарий: четыре закрытых вечера, потом утренняя запись сна."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        (self.root / "tracking").mkdir()
        lines = [
            json.dumps({"v": 2, "date": d, "day_score": 7, "check_done": "full", "day_type": "normal"})
            for d in ("2026-08-08", "2026-08-09", "2026-08-10", "2026-08-11")
        ]
        (self.root / "tracking" / "metrics-2026.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def tearDown(self):
        self.dir.cleanup()

    def test_streak_survives_morning_sleep_entry(self):
        before = run("report.py", "--streak", root=self.root, now="2026-08-12T09:00:00").stdout.strip()
        self.assertEqual(before, "4")
        res = run("checkin.py", "--sleep-h", "7", "--bedtime", "01:00", "--wake", "08:00", "--rested", "6",
                  root=self.root, now="2026-08-12T09:00:00")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("стрик 4", res.stdout, res.stdout)
        after = run("report.py", "--streak", root=self.root, now="2026-08-12T09:05:00").stdout.strip()
        self.assertEqual(after, "4", "утренняя запись сна не должна ронять стрик")

    def test_doctor_says_evening_still_open(self):
        run("checkin.py", "--sleep-h", "7", root=self.root, now="2026-08-12T09:00:00")
        out = run("doctor.py", root=self.root, now="2026-08-12T09:05:00").stdout
        self.assertNotIn("сегодня (2026-08-12) закрыт", out, "день не закрыт, доктор не должен так говорить")
        self.assertIn("стрик 4", out)

    def test_hook_reminds_about_tonight(self):
        run("checkin.py", "--sleep-h", "7", root=self.root, now="2026-08-12T09:00:00")
        evening = run("doctor.py", "--hook", root=self.root, now="2026-08-12T21:00:00").stdout
        self.assertIn("не закрыт", evening, "вечером хук обязан напомнить про незакрытый день")
        morning = run("doctor.py", "--hook", root=self.root, now="2026-08-12T09:30:00").stdout
        self.assertEqual(morning.strip(), "", "утром про сегодняшний вечер молчим")

    def test_hook_silent_after_evening_closed(self):
        run("checkin.py", "--day-score", "8", "--check-done", "full",
            root=self.root, now="2026-08-12T22:00:00")
        out = run("doctor.py", "--hook", root=self.root, now="2026-08-12T23:00:00").stdout
        self.assertEqual(out.strip(), "")

    def test_backfill_shows_which_day_was_written(self):
        res = run("checkin.py", "--date", "2026-08-07", "--day-score", "6", "--check-done", "min",
                  root=self.root, now="2026-08-12T09:00:00")
        self.assertIn("2026-08-07", res.stdout)
        self.assertIn("стрик", res.stdout.lower())


class TimezoneTest(unittest.TestCase):
    """Таймзона взята с машины: на сервере это UTC, а человек живёт в своём поясе."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        (self.root / "tracking").mkdir()
        (self.root / ".claude").mkdir()
        (self.root / ".claude" / "settings.json").write_text(
            json.dumps({"permissions": {"allow": ["Bash(python3 tools/checkin.py:*)",
                                                  "Bash(python3 tools/report.py:*)",
                                                  "Bash(python3 tools/doctor.py:*)"]}}), encoding="utf-8")
        (self.root / ".gitignore").write_text(
            "tracking/metrics-*.jsonl\ntracking/daily/**\nopen-loops.md\nstate.md\n", encoding="utf-8")

    def tearDown(self):
        self.dir.cleanup()

    def test_doctor_warns_when_config_tz_far_from_system(self):
        (self.root / "config.json").write_text('{"tz": "Pacific/Auckland", "day_rollover": "05:00"}', encoding="utf-8")
        out = run("doctor.py", root=self.root, now="2026-08-12T10:00:00").stdout
        self.assertIn("часов", out.lower(), out)
        self.assertIn("Pacific/Auckland", out)

    def test_doctor_quiet_when_tz_matches(self):
        import time

        local = "Europe/Moscow" if time.timezone == -10800 else None
        if local is None:
            self.skipTest("системная зона не Москва — сравнивать нечего")
        (self.root / "config.json").write_text('{"tz": "Europe/Moscow", "day_rollover": "05:00"}', encoding="utf-8")
        out = run("doctor.py", root=self.root, now="2026-08-12T10:00:00").stdout
        self.assertNotIn("расходится", out)

    def test_installer_takes_tz_from_env(self):
        pack = TOOLS.parent
        subprocess.run(["rsync", "-a", "--exclude", "__pycache__", "--exclude", "me", f"{pack}/", f"{self.root}/"],
                       check=True, capture_output=True)
        (self.root / "me" / "config.json").unlink(missing_ok=True)
        env = {k: v for k, v in os.environ.items()
               if k not in ("COACH_ROOT", "COACH_ME", "COACH_NOW", "COACH_TZ")}
        env["COACH_TZ"] = "Asia/Novosibirsk"
        res = subprocess.run(["bash", "scripts/install.sh"], cwd=self.root, capture_output=True, text=True, env=env)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        cfg = json.loads((self.root / "me" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["tz"], "Asia/Novosibirsk")
        self.assertIn("chat_id", cfg, "движку нужен слот под чат человека")
        self.assertIn("schedule", cfg, "расписание ритуалов задаётся конфигом, а не кодом")


class RestoreTest(unittest.TestCase):
    """Человеку нужна не диагностика, а «верни как было»."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        (self.root / "tracking").mkdir()

    def tearDown(self):
        self.dir.cleanup()

    def rows(self):
        path = self.root / "tracking" / "metrics-2026.jsonl"
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]

    def test_snapshots_rotate_not_overwrite(self):
        for day, score in (("2026-08-10", 6), ("2026-08-11", 7), ("2026-08-12", 8)):
            run("checkin.py", "--date", day, "--day-score", str(score), "--check-done", "full",
                root=self.root, now="2026-08-12T22:00:00")
        snaps = sorted((self.root / "tracking").glob("metrics-2026.jsonl.bak*"))
        self.assertGreaterEqual(len(snaps), 2, "снимок один и перезаписывается — откатываться некуда")

    def test_restore_lists_and_applies(self):
        run("checkin.py", "--date", "2026-08-10", "--day-score", "6", "--check-done", "full",
            root=self.root, now="2026-08-10T22:00:00")
        run("checkin.py", "--date", "2026-08-11", "--day-score", "7", "--check-done", "full",
            root=self.root, now="2026-08-11T22:00:00")
        listing = run("restore.py", root=self.root, now="2026-08-12T10:00:00")
        self.assertEqual(listing.returncode, 0, listing.stderr)
        self.assertIn("1", listing.stdout, "снимки нумеруются, чтобы человек мог выбрать")

        # ломаем файл руками, как это делает человек или сбой
        (self.root / "tracking" / "metrics-2026.jsonl").write_text("", encoding="utf-8")
        applied = run("restore.py", "--apply", "1", root=self.root, now="2026-08-12T10:05:00")
        self.assertEqual(applied.returncode, 0, applied.stderr)
        self.assertGreaterEqual(len(self.rows()), 1, "восстановление не вернуло данные")

    def test_restore_keeps_broken_version_before_applying(self):
        run("checkin.py", "--date", "2026-08-10", "--day-score", "6", "--check-done", "full",
            root=self.root, now="2026-08-10T22:00:00")
        run("checkin.py", "--date", "2026-08-11", "--day-score", "7", "--check-done", "full",
            root=self.root, now="2026-08-11T22:00:00")
        (self.root / "tracking" / "metrics-2026.jsonl").write_text("сломано\n", encoding="utf-8")
        run("restore.py", "--apply", "1", root=self.root, now="2026-08-12T10:00:00")
        rescued = list((self.root / "tracking").glob("*before-restore*"))
        self.assertTrue(rescued, "версия до восстановления должна сохраниться")


class PrivacyTest(unittest.TestCase):
    """Защита записей проверяется фактом игнорирования в git, а не подстрокой в .gitignore."""

    PERSONAL = [
        "tracking/metrics-2026.jsonl",
        "tracking/daily/2026-08/12.md",
        "tracking/daily/2026-08-12.md",  # плоский файл — модель пишет и так
        "core/profile.md",
        "goals.md",
        "state.md",
        "config.json",
        "open-loops.md",
        "decisions.md",
        "commitments.md",
        "patterns/procrastination.md",
        "weekly/2026-W33.md",
        "monthly/2026-08.md",
    ]

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        pack = TOOLS.parent
        for name in (".gitignore",):
            (self.root / name).write_text((pack / name).read_text(encoding="utf-8"), encoding="utf-8")
        (self.root / ".claude").mkdir()
        (self.root / ".claude" / "settings.json").write_text(
            (pack / ".claude" / "settings.json").read_text(encoding="utf-8"), encoding="utf-8"
        )
        (self.root / "config.json").write_text('{"tz": "Europe/Moscow", "day_rollover": "05:00"}', encoding="utf-8")
        for rel in self.PERSONAL:
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("личное\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True, capture_output=True)

    def tearDown(self):
        self.dir.cleanup()

    def not_ignored(self):
        out = []
        for rel in self.PERSONAL:
            res = subprocess.run(["git", "check-ignore", "-q", rel], cwd=self.root, capture_output=True)
            if res.returncode != 0:
                out.append(rel)
        return out

    def test_every_personal_path_is_ignored(self):
        self.assertEqual(self.not_ignored(), [], "эти личные файлы уедут в публичный репозиторий")

    def test_git_add_all_picks_nothing_personal(self):
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True, capture_output=True)
        staged = subprocess.run(
            ["git", "diff", "--cached", "--name-only"], cwd=self.root, capture_output=True, text=True
        ).stdout.split()
        leaked = [p for p in staged if p in self.PERSONAL]
        self.assertEqual(leaked, [], "автокоммит офиса утащил личное в индекс")

    def test_doctor_checks_real_ignore_not_substrings(self):
        """.gitignore с нужными подстроками, но не закрывающий дневник, должен ловиться."""
        (self.root / ".gitignore").write_text(
            "# metrics-20 и tracking/daily упомянуты, но правил нет\n", encoding="utf-8"
        )
        res = run("doctor.py", root=self.root, now="2026-08-12T10:00:00")
        self.assertEqual(res.returncode, 1, res.stdout)
        self.assertIn("git", res.stdout.lower())


class BootstrapTest(unittest.TestCase):
    """Накопительные файлы (петли, решения, паттерны) обязаны разворачиваться из шаблонов."""

    # шаблон в фундаменте → рабочая копия в личном
    WORKING = [
        ("open-loops.template.md", "me/business/open-loops.md"),
        ("decisions.template.md", "me/business/decisions.md"),
        ("commitments.template.md", "me/business/commitments.md"),
        ("patterns/procrastination.template.md", "me/personal/patterns/procrastination.md"),
    ]

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        pack = TOOLS.parent
        subprocess.run(
            ["rsync", "-a", "--exclude", "__pycache__", "--exclude", "me", f"{pack}/", f"{self.root}/"],
            check=True, capture_output=True,
        )

    def tearDown(self):
        self.dir.cleanup()

    def bootstrap(self):
        subprocess.run(["bash", "scripts/bootstrap.sh"], cwd=self.root, check=True, capture_output=True)

    def test_templates_exist_for_accumulating_files(self):
        for template, _ in self.WORKING:
            path = self.root / template
            self.assertTrue(path.exists(), f"нет шаблона {path.name} — файл будет ездить в git заполненным")

    def test_bootstrap_creates_working_copies(self):
        self.bootstrap()
        for _, rel in self.WORKING:
            self.assertTrue((self.root / rel).exists(), f"bootstrap не создал {rel}")

    def test_bootstrap_does_not_touch_existing(self):
        self.bootstrap()
        marked = self.root / "me" / "business" / "open-loops.md"
        marked.write_text("моя живая петля\n", encoding="utf-8")
        self.bootstrap()
        self.assertEqual(marked.read_text(encoding="utf-8"), "моя живая петля\n")


if __name__ == "__main__":
    unittest.main()
