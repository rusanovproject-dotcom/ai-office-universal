"""Граница «фундамент / личное»: всё, во что коуч пишет по ходу жизни, лежит под `me/`.

Зачем это тесты, а не договорённость: принцип 7 конституции («наше» и «его» разделены на
уровне путей) помечен как хук — «правило, нарушенное дважды, становится хуком». Инцидент
/update-office снёс людям их правки ровно потому, что граница держалась прозой.

Здесь проверяются следы на диске: куда пишут скрипты, что видит doctor, что делает установщик.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parents[2]
TOOLS = PACK / "tools"


def run(script, *args, root=None, me=None, now=None):
    env = dict(os.environ)
    if root:
        env["COACH_ROOT"] = str(root)
    if me:
        env["COACH_ME"] = str(me)
    if now:
        env["COACH_NOW"] = now
    return subprocess.run(
        [sys.executable, str(TOOLS / script), *args],
        capture_output=True, text=True, env=env,
    )


class MeRootDefaultTest(unittest.TestCase):
    """По умолчанию личный корень — `<фундамент>/me`, а не сам фундамент."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)

    def tearDown(self):
        self.dir.cleanup()

    def test_checkin_writes_under_me(self):
        res = run("checkin.py", "--day-score", "8", "--check-done", "full",
                  root=self.root, now="2026-08-12T22:00:00")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(
            (self.root / "me" / "tracking" / "metrics-2026.jsonl").exists(),
            "метрики обязаны лечь в me/tracking — это личное",
        )
        self.assertFalse(
            (self.root / "tracking" / "metrics-2026.jsonl").exists(),
            "в фундаменте личных метрик быть не должно",
        )

    def seed_metrics(self, line):
        """Кладём строку дня РУКАМИ в me/tracking — так проверяем, что читатель идёт туда."""
        path = self.root / "me" / "tracking" / "metrics-2026.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(line, ensure_ascii=False) + "\n")
        return path

    def test_report_reads_from_me(self):
        self.seed_metrics({"v": 2, "date": "2026-08-12", "day_score": 7, "check_done": "full"})
        res = run("report.py", "--date", "2026-08-12", "--json",
                  root=self.root, now="2026-08-12T22:30:00")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn('"day_score": 7', res.stdout.replace("'", '"'))

    def test_restore_looks_for_snapshots_under_me(self):
        metrics = self.seed_metrics({"v": 2, "date": "2026-08-12", "day_score": 7,
                                     "check_done": "full"})
        snap = metrics.parent / "metrics-2026.jsonl.bak.2026-08-12T2200"
        snap.write_text(metrics.read_text(encoding="utf-8"), encoding="utf-8")
        res = run("restore.py", root=self.root, now="2026-08-12T23:30:00")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("что могу вернуть", res.stdout,
                      "снимки лежат в me/tracking, restore обязан их видеть")


class MeRootOverrideTest(unittest.TestCase):
    """COACH_ME двигает личное отдельно от фундамента — личное может жить вне пака."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name) / "pack"
        self.me = Path(self.dir.name) / "elsewhere"
        self.root.mkdir()
        self.me.mkdir()

    def tearDown(self):
        self.dir.cleanup()

    def test_checkin_honours_coach_me(self):
        res = run("checkin.py", "--day-score", "6", "--check-done", "min",
                  root=self.root, me=self.me, now="2026-08-12T22:00:00")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue((self.me / "tracking" / "metrics-2026.jsonl").exists())
        self.assertFalse((self.root / "me").exists(),
                         "при заданном COACH_ME пак не должен обзаводиться своим me/")

    def test_config_is_read_from_me(self):
        (self.me).mkdir(exist_ok=True)
        (self.me / "config.json").write_text(
            json.dumps({"tz": "Asia/Tokyo", "day_rollover": "05:00"}), encoding="utf-8")
        (self.root / "config.json").write_text(
            json.dumps({"tz": "Europe/Moscow", "day_rollover": "05:00"}), encoding="utf-8")
        res = run("doctor.py", root=self.root, me=self.me, now="2026-08-12T12:00:00")
        self.assertIn("Asia/Tokyo", res.stdout,
                      "конфиг человека живёт в me/, конфиг из фундамента не должен побеждать")


class DoctorBoundaryTest(unittest.TestCase):
    """doctor смотрит в два корня: шаблоны и разрешения — в фундаменте, данные — в me/."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        (self.root / "me").mkdir()
        (self.root / "me" / "config.json").write_text(
            json.dumps({"tz": "Europe/Moscow", "day_rollover": "05:00"}), encoding="utf-8")

    def tearDown(self):
        self.dir.cleanup()

    def test_missing_working_files_are_reported_at_me_paths(self):
        (self.root / "core").mkdir()
        (self.root / "core" / "profile.template.md").write_text("шаблон", encoding="utf-8")
        (self.root / "goals.template.md").write_text("шаблон", encoding="utf-8")
        res = run("doctor.py", root=self.root, now="2026-08-12T12:00:00")
        self.assertIn("me/personal/core/profile.md", res.stdout)
        self.assertIn("me/business/goals.md", res.stdout)

    def test_working_files_found_at_me_paths(self):
        (self.root / "core").mkdir()
        (self.root / "core" / "profile.template.md").write_text("шаблон", encoding="utf-8")
        (self.root / "goals.template.md").write_text("шаблон", encoding="utf-8")
        (self.root / "state.template.md").write_text("шаблон", encoding="utf-8")
        for rel in ("me/personal/core/profile.md", "me/business/goals.md", "me/state.md"):
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("рабочий", encoding="utf-8")
        res = run("doctor.py", root=self.root, now="2026-08-12T12:00:00")
        self.assertIn("рабочие файлы на месте", res.stdout)

    def test_privacy_check_asks_git_about_me_paths(self):
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        (self.root / ".gitignore").write_text("# пусто\n", encoding="utf-8")
        res = run("doctor.py", root=self.root, now="2026-08-12T12:00:00")
        self.assertIn("git НЕ закрывает твои записи", res.stdout)
        self.assertIn("me/", res.stdout, "утечкой считается путь под me/, а не старый корневой")

    def test_privacy_check_passes_when_me_is_closed(self):
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        (self.root / ".gitignore").write_text("me/\n", encoding="utf-8")
        res = run("doctor.py", root=self.root, now="2026-08-12T12:00:00")
        self.assertIn("твои записи закрыты", res.stdout)

    def test_legacy_personal_files_in_foundation_are_flagged(self):
        """Старый инстанс держит личное в корне пака — doctor обязан сказать это вслух."""
        (self.root / "goals.md").write_text("мои цели", encoding="utf-8")
        res = run("doctor.py", root=self.root, now="2026-08-12T12:00:00")
        self.assertIn("старая раскладка", res.stdout)


class BootstrapSkeletonTest(unittest.TestCase):
    """Установщик разворачивает дерево me/ по ARCHITECTURE и никогда не трогает уже лежащее."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        # Копия фундамента: скрипты и ВСЕ шаблоны, без единого личного файла.
        shutil.copytree(PACK / "tools", self.root / "tools",
                        ignore=shutil.ignore_patterns("tests", "__pycache__"))
        (self.root / "scripts").mkdir()
        src = PACK / "scripts" / "bootstrap.sh"
        (self.root / "scripts" / src.name).write_bytes(src.read_bytes())
        for template in list(PACK.glob("*.template.*")) + list(PACK.glob("*/*.template.*")):
            dest = self.root / template.relative_to(PACK)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(template.read_bytes())

    def tearDown(self):
        self.dir.cleanup()

    def bootstrap(self):
        env = dict(os.environ)
        env["COACH_ROOT"] = str(self.root)   # иначе установщик развернёт дерево в живом паке
        env.pop("COACH_ME", None)
        return subprocess.run(["bash", "scripts/bootstrap.sh"], cwd=self.root,
                              capture_output=True, text=True, env=env)

    def test_creates_tree_from_architecture(self):
        res = self.bootstrap()
        self.assertEqual(res.returncode, 0, res.stderr)
        for rel in (
            "me/business/projects-notes",
            "me/data",
            "me/personal/core",
            "me/personal/patterns",
            "me/personal/diary",
            "me/inbox/transcripts",
            "me/tracking",
            "me/weekly",
        ):
            self.assertTrue((self.root / rel).is_dir(), f"нет каталога {rel}")
        for rel in (
            "me/business/goals.md",
            "me/business/commitments.md",
            "me/business/decisions.md",
            "me/business/open-loops.md",
            "me/personal/core/profile.md",
            "me/personal/patterns/energy.md",
            "me/state.md",
            "me/overrides.md",
        ):
            self.assertTrue((self.root / rel).is_file(), f"нет файла {rel}")

    def test_nothing_lands_in_foundation_root(self):
        self.bootstrap()
        for rel in ("goals.md", "state.md", "commitments.md", "core/profile.md"):
            self.assertFalse((self.root / rel).exists(),
                             f"{rel} — личное, в фундаменте ему не место")

    def test_rerun_does_not_touch_anything_under_me(self):
        """Критерий приёмки спеки: апдейтер фундамента не меняет ни один файл под me/."""
        self.bootstrap()
        (self.root / "me" / "business" / "goals.md").write_text(
            "мои настоящие цели", encoding="utf-8")
        before = {
            p: p.read_bytes()
            for p in sorted((self.root / "me").rglob("*")) if p.is_file()
        }
        res = self.bootstrap()
        self.assertEqual(res.returncode, 0, res.stderr)
        after = {
            p: p.read_bytes()
            for p in sorted((self.root / "me").rglob("*")) if p.is_file()
        }
        self.assertEqual(before, after, "повторный прогон изменил личные файлы")


if __name__ == "__main__":
    unittest.main()
