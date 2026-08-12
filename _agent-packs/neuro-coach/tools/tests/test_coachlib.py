"""Тесты ядра: логический день, upsert/merge, дубли, стрик, заряд, столбики.

Запуск (из папки коуча):  python3 -m unittest discover tools/tests
"""

import json
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import coachlib  # noqa: E402


class LogicalDayTest(unittest.TestCase):
    """Сутки переключаются в 05:00 — чек в 01:30 идёт во вчерашнюю дату."""

    def test_night_check_goes_to_yesterday(self):
        self.assertEqual(
            coachlib.logical_date(datetime(2026, 8, 12, 1, 30)),
            date(2026, 8, 11),
        )

    def test_just_before_rollover_is_still_yesterday(self):
        self.assertEqual(
            coachlib.logical_date(datetime(2026, 8, 12, 4, 59)),
            date(2026, 8, 11),
        )

    def test_rollover_moment_is_today(self):
        self.assertEqual(
            coachlib.logical_date(datetime(2026, 8, 12, 5, 0)),
            date(2026, 8, 12),
        )

    def test_evening_is_today(self):
        self.assertEqual(
            coachlib.logical_date(datetime(2026, 8, 12, 23, 10)),
            date(2026, 8, 12),
        )

    def test_month_boundary(self):
        self.assertEqual(
            coachlib.logical_date(datetime(2026, 9, 1, 2, 0)),
            date(2026, 8, 31),
        )


class SleepScoreTest(unittest.TestCase):
    """Таблица из metrics-schema.md — недосып бьёт сильнее пересыпа."""

    def test_table(self):
        table = {8: 10.0, 7: 8.4, 6: 6.8, 5: 5.2, 4: 3.6, 3: 2.0, 9: 9.2, 10: 8.4}
        for hours, expected in table.items():
            self.assertAlmostEqual(coachlib.sleep_score(hours), expected, places=2, msg=f"{hours}ч")

    def test_clamped(self):
        self.assertEqual(coachlib.sleep_score(0), 0.0)
        self.assertEqual(coachlib.sleep_score(24), 0.0)


class ChargeTest(unittest.TestCase):
    """Контрольные точки формулы Заряда из metrics-schema.md."""

    def test_control_points(self):
        cases = [
            ({"day_score": 10, "energy": 10, "focus": 10, "stress": 0, "sleep_h": 8}, 10.0),
            ({"day_score": 0, "energy": 0, "focus": 0, "stress": 10, "sleep_h": 0}, 0.0),
            ({"day_score": 9, "energy": 8, "focus": 9, "stress": 3, "sleep_h": 8}, 8.6),
            ({"day_score": 9, "energy": 8, "focus": 9, "stress": 3, "sleep_h": 4}, 7.32),
            ({"day_score": 6, "energy": 6, "focus": 5, "stress": 4, "sleep_h": 8}, 6.6),
            ({"day_score": 8, "energy": 7, "focus": 8, "stress": 3, "sleep_h": 5}, 7.04),
        ]
        for row, expected in cases:
            value, estimate = coachlib.charge(row)
            self.assertAlmostEqual(value, expected, places=2, msg=str(row))
            self.assertFalse(estimate, msg="полные данные — не прикидка")

    def test_no_sleep_is_estimate_over_four(self):
        value, estimate = coachlib.charge({"day_score": 8, "energy": 6, "focus": 6, "stress": 4})
        self.assertAlmostEqual(value, 6.5, places=2)
        self.assertTrue(estimate)

    def test_only_day_score(self):
        value, estimate = coachlib.charge({"day_score": 7})
        self.assertAlmostEqual(value, 7.0, places=2)
        self.assertTrue(estimate)

    def test_empty_row(self):
        value, estimate = coachlib.charge({"check_done": "none"})
        self.assertIsNone(value)
        self.assertTrue(estimate)


class StoreUpsertTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        (self.root / "tracking").mkdir()

    def tearDown(self):
        self.dir.cleanup()

    def _lines(self, year=2026):
        path = self.root / "tracking" / f"metrics-{year}.jsonl"
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]

    def test_creates_row(self):
        store = coachlib.Store(self.root)
        store.upsert("2026-08-11", {"day_score": 7, "check_done": "full"})
        store.save()
        rows = self._lines()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["day_score"], 7)
        self.assertEqual(rows[0]["v"], 2)
        self.assertEqual(rows[0]["date"], "2026-08-11")

    def test_morning_merges_into_evening_row(self):
        """Утро дописывает сон в ту же строку — вечерние поля целы."""
        store = coachlib.Store(self.root)
        store.upsert("2026-08-11", {"day_score": 7, "energy": 6, "check_done": "full", "tasks_done": 2})
        store.save()

        store2 = coachlib.Store(self.root)
        store2.upsert("2026-08-11", {"sleep_h": 7, "bedtime": "01:00", "wake": "08:00"})
        store2.save()

        rows = self._lines()
        self.assertEqual(len(rows), 1, "одна дата — одна строка")
        self.assertEqual(rows[0]["day_score"], 7)
        self.assertEqual(rows[0]["energy"], 6)
        self.assertEqual(rows[0]["tasks_done"], 2)
        self.assertEqual(rows[0]["sleep_h"], 7)

    def test_repeat_checkin_does_not_erase_fields(self):
        store = coachlib.Store(self.root)
        store.upsert("2026-08-11", {"day_score": 7, "energy": 6, "stress": 4, "focus": 5})
        store.save()
        store2 = coachlib.Store(self.root)
        store2.upsert("2026-08-11", {"day_score": 8})
        store2.save()
        row = self._lines()[0]
        self.assertEqual(row["day_score"], 8, "новое значение перекрывает")
        self.assertEqual(row["energy"], 6, "не переданное поле не стирается")
        self.assertEqual(row["focus"], 5)

    def test_explicit_null_clears_field(self):
        store = coachlib.Store(self.root)
        store.upsert("2026-08-11", {"day_score": 7, "energy": 6})
        store.save()
        store2 = coachlib.Store(self.root)
        store2.upsert("2026-08-11", {"energy": None})
        store2.save()
        row = self._lines()[0]
        self.assertIsNone(row.get("energy"))
        self.assertEqual(row["day_score"], 7)

    def test_existing_duplicate_is_merged_not_tripled(self):
        """В файле уже две строки на дату — свести, а не добавить третью."""
        path = self.root / "tracking" / "metrics-2026.jsonl"
        path.write_text(
            json.dumps({"v": 2, "date": "2026-08-11", "day_score": 6, "energy": 5}, ensure_ascii=False)
            + "\n"
            + json.dumps({"v": 2, "date": "2026-08-11", "check_done": "full", "tasks_done": 1}, ensure_ascii=False)
            + "\n",
            encoding="utf-8",
        )
        store = coachlib.Store(self.root)
        self.assertEqual(store.duplicates_merged, 1)
        store.upsert("2026-08-11", {"focus": 7})
        store.save()
        rows = self._lines()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["day_score"], 6)
        self.assertEqual(rows[0]["check_done"], "full")
        self.assertEqual(rows[0]["tasks_done"], 1)
        self.assertEqual(rows[0]["focus"], 7)

    def test_broken_line_is_quarantined_not_lost(self):
        path = self.root / "tracking" / "metrics-2026.jsonl"
        path.write_text(
            json.dumps({"v": 2, "date": "2026-08-10", "day_score": 6}, ensure_ascii=False)
            + "\n{ это не json\n"
            + json.dumps({"v": 2, "date": "2026-08-11", "day_score": 7}, ensure_ascii=False)
            + "\n",
            encoding="utf-8",
        )
        store = coachlib.Store(self.root)
        self.assertEqual(len(store.broken), 1)
        store.upsert("2026-08-12", {"day_score": 8})
        store.save()
        rows = self._lines()
        self.assertEqual([r["date"] for r in rows], ["2026-08-10", "2026-08-11", "2026-08-12"])
        quarantine = self.root / "tracking" / "metrics-2026.jsonl.broken"
        self.assertTrue(quarantine.exists(), "битая строка сохранена в карантин, не потеряна")
        self.assertIn("это не json", quarantine.read_text(encoding="utf-8"))

    def test_backup_written_before_rewrite(self):
        store = coachlib.Store(self.root)
        store.upsert("2026-08-11", {"day_score": 7})
        store.save()
        store2 = coachlib.Store(self.root)
        store2.upsert("2026-08-12", {"day_score": 8})
        store2.save()
        backups = sorted((self.root / "tracking").glob("metrics-2026.jsonl.bak.*"))
        self.assertTrue(backups, "снимок перед перезаписью не сделан")
        rows = [json.loads(x) for x in backups[-1].read_text(encoding="utf-8").splitlines() if x.strip()]
        self.assertEqual([r["date"] for r in rows], ["2026-08-11"], "бэкап — версия ДО записи")

    def test_rows_sorted_by_date(self):
        store = coachlib.Store(self.root)
        store.upsert("2026-08-12", {"day_score": 8})
        store.upsert("2026-08-10", {"day_score": 6})
        store.upsert("2026-08-11", {"day_score": 7})
        store.save()
        self.assertEqual([r["date"] for r in self._lines()], ["2026-08-10", "2026-08-11", "2026-08-12"])

    def test_year_boundary_writes_into_own_file(self):
        store = coachlib.Store(self.root)
        store.upsert("2026-12-31", {"day_score": 7, "check_done": "full"})
        store.upsert("2027-01-01", {"day_score": 8, "check_done": "full"})
        store.save()
        self.assertEqual([r["date"] for r in self._lines(2026)], ["2026-12-31"])
        self.assertEqual([r["date"] for r in self._lines(2027)], ["2027-01-01"])
        self.assertEqual(len(coachlib.Store(self.root).rows), 2, "оба года читаются вместе")

    def test_charge_recomputed_on_write(self):
        store = coachlib.Store(self.root)
        store.upsert("2026-08-11", {"day_score": 9, "energy": 8, "focus": 9, "stress": 3, "sleep_h": 8})
        store.save()
        self.assertAlmostEqual(self._lines()[0]["charge"], 8.6, places=2)


def rows_from(spec):
    """[('2026-08-11', 'full'), ('2026-08-10', 'freeze')] → строки метрик."""
    out = []
    for day, kind in spec:
        if kind == "freeze":
            out.append({"date": day, "check_done": "none", "day_type": "freeze"})
        elif kind == "rest":
            out.append({"date": day, "check_done": "min", "day_type": "rest"})
        elif kind == "none":
            out.append({"date": day, "check_done": "none", "day_type": "normal"})
        else:
            out.append({"date": day, "check_done": kind, "day_type": "normal"})
    return out


class StreakTest(unittest.TestCase):
    def test_simple_chain(self):
        rows = rows_from([("2026-08-12", "full"), ("2026-08-11", "min"), ("2026-08-10", "full")])
        self.assertEqual(coachlib.streak(rows, date(2026, 8, 12)), 3)

    def test_grace_for_today(self):
        """Нет строки за сегодня — стрик не рвётся, считаем от вчера."""
        rows = rows_from([("2026-08-11", "full"), ("2026-08-10", "full")])
        self.assertEqual(coachlib.streak(rows, date(2026, 8, 12)), 2)

    def test_missing_past_day_breaks(self):
        rows = rows_from([("2026-08-12", "full"), ("2026-08-10", "full"), ("2026-08-09", "full")])
        self.assertEqual(coachlib.streak(rows, date(2026, 8, 12)), 1)

    def test_freeze_is_stepped_over(self):
        """Заморозка не рвёт цепь и не даёт +1."""
        rows = rows_from([("2026-08-12", "full"), ("2026-08-11", "freeze"), ("2026-08-10", "full")])
        self.assertEqual(coachlib.streak(rows, date(2026, 8, 12)), 2)

    def test_rest_adds_one(self):
        rows = rows_from([("2026-08-12", "rest"), ("2026-08-11", "full")])
        self.assertEqual(coachlib.streak(rows, date(2026, 8, 12)), 2)

    def test_explicit_empty_day_breaks(self):
        rows = rows_from([("2026-08-12", "full"), ("2026-08-11", "none"), ("2026-08-10", "full")])
        self.assertEqual(coachlib.streak(rows, date(2026, 8, 12)), 1)

    def test_day_type_checked_before_check_done(self):
        """freeze-строка имеет check_done:none — порядок проверок важен."""
        rows = rows_from([("2026-08-11", "freeze"), ("2026-08-10", "full")])
        self.assertEqual(coachlib.streak(rows, date(2026, 8, 11)), 1)

    def test_empty_history(self):
        self.assertEqual(coachlib.streak([], date(2026, 8, 12)), 0)

    def test_first_day(self):
        rows = rows_from([("2026-08-12", "full")])
        self.assertEqual(coachlib.streak(rows, date(2026, 8, 12)), 1)

    def test_best_streak_over_history(self):
        rows = rows_from(
            [
                ("2026-08-01", "full"),
                ("2026-08-02", "full"),
                ("2026-08-03", "full"),
                ("2026-08-05", "full"),
                ("2026-08-06", "full"),
            ]
        )
        self.assertEqual(coachlib.best_streak(rows), 3)

    def test_best_streak_counts_freeze_as_bridge(self):
        rows = rows_from(
            [("2026-08-01", "full"), ("2026-08-02", "freeze"), ("2026-08-03", "full"), ("2026-08-04", "rest")]
        )
        self.assertEqual(coachlib.best_streak(rows), 3)


class OpenDayTest(unittest.TestCase):
    """«Строка есть» ≠ «чек закрыт». Утренний такт пишет сон — день от этого не закрыт."""

    MORNING = {"date": "2026-08-12", "sleep_h": 7, "bedtime": "01:00", "wake": "08:00", "rested": 6}

    def _history(self):
        return rows_from(
            [("2026-08-08", "full"), ("2026-08-09", "full"), ("2026-08-10", "full"), ("2026-08-11", "full")]
        )

    def test_morning_row_does_not_break_streak(self):
        rows = self._history() + [self.MORNING]
        self.assertEqual(coachlib.streak(rows, date(2026, 8, 12)), 4, "утренняя запись сна обнулила стрик")

    def test_evening_after_morning_adds_one(self):
        row = dict(self.MORNING)
        row.update({"day_score": 8, "check_done": "full", "day_type": "normal"})
        rows = self._history() + [row]
        self.assertEqual(coachlib.streak(rows, date(2026, 8, 12)), 5)

    def test_unclosed_past_day_breaks_like_a_gap(self):
        """Вчера была только запись сна, вечер не закрыт — цепь рвётся, как при пропуске."""
        rows = self._history() + [{"date": "2026-08-12", "sleep_h": 7}, rows_from([("2026-08-13", "full")])[0]]
        self.assertEqual(coachlib.streak(rows, date(2026, 8, 13)), 1)

    def test_explicit_empty_day_today_still_breaks(self):
        rows = self._history() + rows_from([("2026-08-12", "none")])
        self.assertEqual(coachlib.streak(rows, date(2026, 8, 12)), 0)

    def test_best_streak_ignores_open_days(self):
        rows = self._history() + [self.MORNING]
        self.assertEqual(coachlib.best_streak(rows), 4)

    def test_is_closed_predicate(self):
        self.assertFalse(coachlib.is_closed(self.MORNING))
        self.assertTrue(coachlib.is_closed({"check_done": "min"}))
        self.assertTrue(coachlib.is_closed({"day_type": "rest", "check_done": "min"}))
        self.assertTrue(coachlib.is_closed({"day_type": "freeze", "check_done": "none"}))
        self.assertFalse(coachlib.is_closed({"check_done": "none", "day_type": "normal"}))


class WeekTest(unittest.TestCase):
    def test_week_dates_are_monday_to_sunday(self):
        days = coachlib.week_dates(date(2026, 8, 12))  # среда
        self.assertEqual(len(days), 7)
        self.assertEqual(days[0], date(2026, 8, 10))
        self.assertEqual(days[6], date(2026, 8, 16))

    def test_bars_seven_columns_gap_is_blank(self):
        rows = [
            {"date": "2026-08-10", "day_score": 7},
            {"date": "2026-08-12", "day_score": 4},
        ]
        bars = coachlib.week_bars(rows, date(2026, 8, 12), field="day_score")
        self.assertEqual(len(bars["cells"]), 7)
        self.assertEqual(bars["cells"][1], " ", "пропущенный день — пробел, а не ноль")
        self.assertNotEqual(bars["cells"][0], " ")
        self.assertEqual(bars["coverage"], 2)

    def test_average_divided_by_coverage(self):
        rows = [
            {"date": "2026-08-10", "day_score": 8},
            {"date": "2026-08-11", "day_score": 6},
        ]
        bars = coachlib.week_bars(rows, date(2026, 8, 12), field="day_score")
        self.assertAlmostEqual(bars["average"], 7.0, places=2)

    def test_first_day_has_no_average_line(self):
        rows = [{"date": "2026-08-10", "day_score": 8}]
        bars = coachlib.week_bars(rows, date(2026, 8, 10), field="day_score")
        self.assertEqual(bars["coverage"], 1)
        self.assertIsNone(bars["average"], "на одном дне среднее не показываем")

    def test_no_data_week(self):
        bars = coachlib.week_bars([], date(2026, 8, 12), field="day_score")
        self.assertEqual(bars["coverage"], 0)
        self.assertIsNone(bars["average"])
        self.assertEqual(set(bars["cells"]), {" "})

    def test_delta_to_previous_week(self):
        rows = [
            {"date": "2026-08-03", "day_score": 5},
            {"date": "2026-08-04", "day_score": 5},
            {"date": "2026-08-10", "day_score": 7},
            {"date": "2026-08-11", "day_score": 7},
        ]
        bars = coachlib.week_bars(rows, date(2026, 8, 12), field="day_score")
        self.assertAlmostEqual(bars["delta"], 2.0, places=2)


class BlockerRepeatTest(unittest.TestCase):
    """Один и тот же затык подряд — это паттерн, и его должен ловить скрипт, а не память модели."""

    def test_third_day_in_a_row(self):
        rows = [
            {"date": "2026-08-10", "blocker": "залипал в телефоне"},
            {"date": "2026-08-11", "blocker": "Залипал в телефоне."},
            {"date": "2026-08-12", "blocker": "залипал  в телефоне"},
        ]
        self.assertEqual(coachlib.blocker_repeat(rows, date(2026, 8, 12)), 3)

    def test_different_blocker_resets(self):
        rows = [
            {"date": "2026-08-10", "blocker": "залипал в телефоне"},
            {"date": "2026-08-11", "blocker": "боялся звонить"},
            {"date": "2026-08-12", "blocker": "боялся звонить"},
        ]
        self.assertEqual(coachlib.blocker_repeat(rows, date(2026, 8, 12)), 2)

    def test_gap_day_breaks_the_chain(self):
        rows = [
            {"date": "2026-08-10", "blocker": "залипал в телефоне"},
            {"date": "2026-08-12", "blocker": "залипал в телефоне"},
        ]
        self.assertEqual(coachlib.blocker_repeat(rows, date(2026, 8, 12)), 1)

    def test_freeze_day_is_stepped_over(self):
        rows = [
            {"date": "2026-08-10", "blocker": "залипал в телефоне"},
            {"date": "2026-08-11", "day_type": "freeze"},
            {"date": "2026-08-12", "blocker": "залипал в телефоне"},
        ]
        self.assertEqual(coachlib.blocker_repeat(rows, date(2026, 8, 12)), 2)

    def test_today_counts_even_if_frozen(self):
        """Сегодня заморозка, но затык назван — сегодняшний день из счёта не выпадает."""
        rows = [
            {"date": "2026-08-11", "blocker": "залипал в телефоне"},
            {"date": "2026-08-12", "day_type": "freeze", "blocker": "залипал в телефоне"},
        ]
        self.assertEqual(coachlib.blocker_repeat(rows, date(2026, 8, 12)), 2)

    def test_no_blocker_today(self):
        rows = [{"date": "2026-08-12", "day_score": 7}]
        self.assertEqual(coachlib.blocker_repeat(rows, date(2026, 8, 12)), 0)


class ValidationTest(unittest.TestCase):
    def test_day_score_out_of_range_rejected(self):
        with self.assertRaises(coachlib.ValidationError):
            coachlib.validate({"day_score": 15})

    def test_check_done_enum(self):
        with self.assertRaises(coachlib.ValidationError):
            coachlib.validate({"check_done": "yes"})

    def test_day_type_enum(self):
        with self.assertRaises(coachlib.ValidationError):
            coachlib.validate({"day_type": "holiday"})

    def test_time_format(self):
        with self.assertRaises(coachlib.ValidationError):
            coachlib.validate({"bedtime": "поздно"})
        coachlib.validate({"bedtime": "01:00"})

    def test_blocker_is_text(self):
        coachlib.validate({"blocker": "залипал в телефоне"})
        with self.assertRaises(coachlib.ValidationError):
            coachlib.validate({"blocker": "x" * 400})

    def test_sane_row_passes(self):
        coachlib.validate(
            {
                "day_score": 7,
                "check_done": "full",
                "tasks_planned": 3,
                "tasks_done": 2,
                "day_type": "normal",
                "energy": 6,
                "stress": 4,
                "focus": 5,
                "sleep_h": 7.5,
                "blocker": None,
            }
        )


if __name__ == "__main__":
    unittest.main()
