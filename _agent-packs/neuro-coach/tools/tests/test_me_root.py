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
    """Окружение собирается явно: унаследованный COACH_ME увёл бы тесты в живое дерево владельца."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("COACH_ROOT", "COACH_ME", "COACH_NOW", "COACH_TZ")}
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
        self.assertNotIn("Europe/Moscow", res.stdout, "конфиг фундамента не должен просачиваться")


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
        self.assertIn("me/tracking/metrics-", res.stdout,
                      "утечкой считается конкретный путь под me/, а не старый корневой")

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
        env = {k: v for k, v in os.environ.items()
               if k not in ("COACH_ROOT", "COACH_ME", "COACH_NOW", "COACH_TZ")}
        env["COACH_ROOT"] = str(self.root)   # иначе установщик развернёт дерево в живом паке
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


class LegacyInstanceTest(unittest.TestCase):
    """Живой инстанс, поставленный ДО разделения корней: данные лежат в корне пака.

    Самый дорогой сценарий всей правки. Человек обновляет пак и получает коуча, который
    читает пустое me/ — стрик обнуляется, история «исчезает». Молчать тут нельзя, а
    двигать личные файлы молча — тем более (принцип 7: обновление в личное не заходит).
    Значит: установщик отказывается разворачивать поверх старой раскладки, doctor падает
    красным и обе стороны называют ОДНУ команду переноса.
    """

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        shutil.copytree(PACK / "tools", self.root / "tools",
                        ignore=shutil.ignore_patterns("tests", "__pycache__"))
        (self.root / "scripts").mkdir()
        for name in ("bootstrap.sh", "install.sh", "gitignore.template"):
            src = PACK / "scripts" / name
            (self.root / "scripts" / name).write_bytes(src.read_bytes())
        for template in list(PACK.glob("*.template.*")) + list(PACK.glob("*/*.template.*")):
            dest = self.root / template.relative_to(PACK)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(template.read_bytes())
        (PACK / "tracking" / "metrics.template.jsonl")  # шаблон метрик уже скопирован выше
        # старая раскладка: три закрытых дня и заполненный профиль в КОРНЕ пака
        (self.root / "tracking").mkdir(exist_ok=True)
        (self.root / "tracking" / "metrics-2026.jsonl").write_text(
            "\n".join(json.dumps({"v": 2, "date": d, "day_score": 7, "check_done": "full",
                                  "day_type": "normal"})
                      for d in ("2026-08-10", "2026-08-11", "2026-08-12")) + "\n",
            encoding="utf-8")
        (self.root / "core").mkdir(exist_ok=True)
        (self.root / "core" / "profile.md").write_text("мой заполненный профиль", encoding="utf-8")
        (self.root / "goals.md").write_text("мои цели", encoding="utf-8")

    def tearDown(self):
        self.dir.cleanup()

    def env(self):
        e = {k: v for k, v in os.environ.items()
             if k not in ("COACH_ROOT", "COACH_ME", "COACH_NOW", "COACH_TZ")}
        e["COACH_ROOT"] = str(self.root)
        return e

    def test_bootstrap_refuses_to_scaffold_over_legacy(self):
        res = subprocess.run(["bash", "scripts/bootstrap.sh"], cwd=self.root,
                             capture_output=True, text=True, env=self.env())
        self.assertNotEqual(res.returncode, 0, "молчаливое согласие тут стоит истории человека")
        out = res.stdout + res.stderr
        self.assertIn("migrate_legacy", out, "надо назвать команду переноса, а не просто отказать")
        self.assertFalse((self.root / "me" / "tracking" / "metrics-2026.jsonl").exists(),
                         "пустой файл метрик поверх живой истории — это и есть обнуление стрика")

    def test_doctor_fails_red_on_legacy(self):
        res = run("doctor.py", root=self.root, now="2026-08-13T10:00:00")
        self.assertEqual(res.returncode, 1, "старая раскладка — это ❌, а не ⚠️")
        self.assertIn("migrate_legacy", res.stdout + res.stderr)

    def test_legacy_detected_by_metrics_alone(self):
        """Человек делал только вечерние чеки: goals.md и state.md он не заводил."""
        (self.root / "goals.md").unlink()
        (self.root / "core" / "profile.md").unlink()
        res = run("doctor.py", root=self.root, now="2026-08-13T10:00:00")
        self.assertEqual(res.returncode, 1, "инстанс с одними метриками — тоже старая раскладка")
        self.assertIn("migrate_legacy", res.stdout + res.stderr)

    def test_migrate_legacy_moves_data_and_keeps_streak(self):
        res = subprocess.run([sys.executable, "tools/migrate_legacy.py", "--apply"],
                             cwd=self.root, capture_output=True, text=True, env=self.env())
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual((self.root / "me" / "personal" / "core" / "profile.md").read_text(
            encoding="utf-8"), "мой заполненный профиль")
        self.assertEqual((self.root / "me" / "business" / "goals.md").read_text(
            encoding="utf-8"), "мои цели")
        streak = subprocess.run([sys.executable, "tools/report.py", "--streak"],
                                cwd=self.root, capture_output=True, text=True,
                                env=dict(self.env(), COACH_NOW="2026-08-12T22:00:00"))
        self.assertEqual(streak.stdout.strip(), "3", "история обязана пережить перенос")
        after = run("doctor.py", root=self.root, now="2026-08-13T10:00:00")
        self.assertNotIn("старая раскладка", after.stdout, "после переноса ругаться не на что")

    def test_migrate_legacy_dry_run_by_default(self):
        res = subprocess.run([sys.executable, "tools/migrate_legacy.py"],
                             cwd=self.root, capture_output=True, text=True, env=self.env())
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse((self.root / "me" / "business" / "goals.md").exists(),
                         "без --apply не двигаем ничего")
        self.assertIn("goals.md", res.stdout)


class PrivacyHardTest(unittest.TestCase):
    """Гарантия, ради которой пак и написан: личное не уезжает в git.

    `.gitignore` не действует на уже отслеживаемый файл. Значит «закрыт правилом» и
    «не уедет» — разные вещи, и doctor обязан различать их, иначе зелёный отчёт врёт
    ровно в том единственном месте, где врать нельзя.
    """

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        (self.root / ".gitignore").write_bytes(
            (PACK / "scripts" / "gitignore.template").read_bytes())
        self.me = self.root / "me"
        (self.me / "tracking").mkdir(parents=True)
        (self.me / "config.json").write_text(
            json.dumps({"tz": "Europe/Moscow", "day_rollover": "05:00"}), encoding="utf-8")

    def tearDown(self):
        self.dir.cleanup()

    def test_real_gitignore_closes_the_whole_me_tree(self):
        for rel in ("personal/diary/2026-07-01.md", "personal/core/people.md",
                    "business/projects-notes/klient.md", "data/life.db",
                    "tracking/body-log.md", "inbox/transcripts/planerka.md",
                    "overrides.md", "weekly/2026-W33.html", "_archive/2026-07/goals-old.md"):
            path = self.me / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("личное", encoding="utf-8")
        res = subprocess.run(["git", "status", "--porcelain", "-uall"],
                             cwd=self.root, capture_output=True, text=True)
        leaked = [line for line in res.stdout.splitlines() if "/me/" in line or line.endswith("me/")]
        self.assertEqual(leaked, [], f"git видит личное: {leaked}")

    def test_personal_dirs_written_next_to_me_are_also_closed(self):
        """Коуч однажды напишет `personal/diary/...` вместо `me/personal/diary/...`."""
        for rel in ("personal/diary/2026-07-01.md", "business/goals.md",
                    "data/life.db", "inbox/note.md"):
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("личное", encoding="utf-8")
            self.assertTrue(
                subprocess.run(["git", "check-ignore", "-q", rel], cwd=self.root).returncode == 0,
                f"{rel} — личное мимо me/, и оно открыто")

    def test_me_as_symlink_is_closed(self):
        """Личное на другом диске — штатный способ. Симлинк git считает файлом, не каталогом."""
        with tempfile.TemporaryDirectory() as other:
            pack = Path(other) / "pack"
            outside = Path(other) / "personal"
            pack.mkdir()
            outside.mkdir()
            (outside / "diary.md").write_text("личное", encoding="utf-8")
            subprocess.run(["git", "init", "-q"], cwd=pack, check=True)
            (pack / ".gitignore").write_bytes((PACK / "scripts" / "gitignore.template").read_bytes())
            (pack / "me").symlink_to(outside)
            res = subprocess.run(["git", "status", "--porcelain", "-uall"],
                                 cwd=pack, capture_output=True, text=True)
            self.assertNotIn("me", res.stdout.replace(".gitignore", ""),
                             "симлинк уносит в git абсолютный путь машины владельца")

    def test_doctor_sees_already_tracked_personal_file(self):
        path = self.me / "personal" / "core" / "profile.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("профиль", encoding="utf-8")
        subprocess.run(["git", "add", "-f", str(path.relative_to(self.root))],
                       cwd=self.root, check=True, capture_output=True)
        res = run("doctor.py", root=self.root, now="2026-08-12T12:00:00")
        self.assertEqual(res.returncode, 1, "файл уже в индексе — правило его не спасёт")
        self.assertIn("git rm --cached", res.stdout,
                      "надо дать команду, которая реально лечит, а не install.sh")

    def test_doctor_does_not_report_green_when_me_is_missing(self):
        missing = Path(self.dir.name) / "nowhere"
        res = run("doctor.py", root=self.root, me=missing, now="2026-08-12T12:00:00")
        self.assertNotIn("твои записи закрыты", res.stdout,
                         "проверять было нечего — значит и говорить «закрыто» нельзя")


class PathHygieneTest(unittest.TestCase):
    """Карта путей в документах не должна расползаться — она уже разъехалась однажды."""

    PERSONAL = ("goals.md", "state.md", "open-loops.md", "decisions.md", "commitments.md",
                "config.json", "overrides.md")

    def test_no_bare_personal_paths_left_in_pack_docs(self):
        import re
        pattern = re.compile(r"`(?!me/)([A-Za-z0-9_./*-]+)`")
        offenders = []
        for path in sorted(PACK.rglob("*.md")):
            if any(part in ("_archive", "__pycache__", "docs", "tests") for part in path.parts):
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                # Строка, где рядом уже стоит полный путь под me/, читается однозначно:
                # `me/business/` (`goals.md` · `commitments.md`) — перечисление внутри него.
                if "`me/" in line:
                    continue
                for token in pattern.findall(line):
                    if ".template." in token or token.endswith("TEMPLATE.md"):
                        continue
                    head = token.split("/")[0]
                    if token in self.PERSONAL or head in ("core", "patterns", "weekly", "monthly", "_archive"):
                        offenders.append(f"{path.relative_to(PACK)}:{number}  `{token}`")
                    if token.startswith("tracking/") and token not in (
                            "tracking/metrics-schema.md", "tracking/procedures.md"):
                        offenders.append(f"{path.relative_to(PACK)}:{number}  `{token}`")
        self.assertEqual(offenders, [], "личные пути без префикса me/:\n" + "\n".join(offenders))


class PackCompletenessTest(unittest.TestCase):
    """Карта путей и сам пак не должны расходиться — это заявленная гарантия коммита."""

    def test_every_working_file_has_a_template_in_the_pack(self):
        sys.path.insert(0, str(TOOLS))
        import coachlib
        missing = [t for t, _ in coachlib.WORKING_FILES if not (PACK / t).exists()]
        self.assertEqual(missing, [], f"нет шаблонов: {missing}")
        self.assertTrue((PACK / "tracking" / "metrics.template.jsonl").exists())

    def test_installer_covers_the_whole_map(self):
        """Каждый элемент WORKING_FILES и ME_DIRS обязан оказаться на диске после установки."""
        sys.path.insert(0, str(TOOLS))
        import coachlib
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(PACK / "tools", root / "tools",
                            ignore=shutil.ignore_patterns("tests", "__pycache__"))
            (root / "scripts").mkdir()
            (root / "scripts" / "bootstrap.sh").write_bytes(
                (PACK / "scripts" / "bootstrap.sh").read_bytes())
            for template in list(PACK.glob("*.template.*")) + list(PACK.glob("*/*.template.*")):
                dest = root / template.relative_to(PACK)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(template.read_bytes())
            env = {k: v for k, v in os.environ.items()
                   if k not in ("COACH_ROOT", "COACH_ME", "COACH_NOW", "COACH_TZ")}
            env["COACH_ROOT"] = str(root)
            res = subprocess.run(["bash", "scripts/bootstrap.sh"], cwd=root,
                                 capture_output=True, text=True, env=env)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            for rel in coachlib.ME_DIRS:
                self.assertTrue((root / "me" / rel).is_dir(), f"каталог не создан: me/{rel}")
            for _, dest in coachlib.WORKING_FILES:
                self.assertTrue((root / "me" / dest).is_file(), f"файл не создан: me/{dest}")
            metrics = list((root / "me" / "tracking").glob("metrics-[0-9][0-9][0-9][0-9].jsonl"))
            self.assertEqual(len(metrics), 1, "файл метрик обязан развернуться из шаблона")


class GitignoreHeuristicTest(unittest.TestCase):
    """Текстовая проверка правил — та, что работает, пока личное ещё вне git."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        (self.root / "me").mkdir()
        (self.root / "me" / "config.json").write_text(
            json.dumps({"tz": "Europe/Moscow", "day_rollover": "05:00"}), encoding="utf-8")

    def tearDown(self):
        self.dir.cleanup()

    def near_miss(self, rules):
        (self.root / ".gitignore").write_text(rules, encoding="utf-8")
        return run("doctor.py", root=self.root, now="2026-08-12T12:00:00")

    def test_lookalike_rules_do_not_count_as_protection(self):
        for rules in ("readme\n", "some/theme\n", "!me/\n", "# me/\n", "home/\n"):
            with self.subTest(rules=rules.strip()):
                res = self.near_miss(rules)
                self.assertEqual(res.returncode, 1, f"«{rules.strip()}» принято за защиту")
                self.assertIn("не закрывает", res.stdout)

    def test_real_rule_is_accepted(self):
        res = self.near_miss("me\nme/\n")
        self.assertIn("выглядит целым", res.stdout)


class BackupCopiesTest(unittest.TestCase):
    """Копия перед миграцией — первое, что делает осторожный человек. И она была открыта."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        (self.root / ".gitignore").write_bytes(
            (PACK / "scripts" / "gitignore.template").read_bytes())

    def tearDown(self):
        self.dir.cleanup()

    def test_hand_made_copies_of_personal_are_closed(self):
        for rel in ("me.backup/personal/core/people.md",
                    "me-old/tracking/metrics-2026.jsonl",
                    "me-old/personal/diary/2026-07-01.md",
                    "goals.md.bak",
                    "tracking/daily-backup/2026-08/12.md"):
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("личное", encoding="utf-8")
        res = subprocess.run(["git", "status", "--porcelain", "-uall"],
                             cwd=self.root, capture_output=True, text=True)
        open_files = [line[3:] for line in res.stdout.splitlines()
                      if not line[3:].startswith(".gitignore")]
        self.assertEqual(open_files, [], f"копии личного открыты для git: {open_files}")


class LegacyVisibilityTest(unittest.TestCase):
    """Про старую раскладку человек должен узнать сам, а не заметив стрик 1."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        (self.root / "tracking").mkdir()
        (self.root / "tracking" / "metrics-2026.jsonl").write_text(
            json.dumps({"v": 2, "date": "2026-08-11", "day_score": 8,
                        "check_done": "full", "day_type": "normal"}) + "\n", encoding="utf-8")

    def tearDown(self):
        self.dir.cleanup()

    def test_session_hook_speaks_up_on_legacy(self):
        """Хук приветствия — единственный ежедневный канал; на пустом me/ он молчал."""
        res = run("doctor.py", "--hook", root=self.root, now="2026-08-12T10:00:00")
        self.assertNotEqual(res.stdout.strip(), "",
                            "хук промолчал ровно в том состоянии, ради которого он нужен")
        self.assertIn("migrate_legacy", res.stdout)

    def test_restore_points_at_legacy_snapshots(self):
        """«Верни как было» показывал ноль снимков рядом с живой историей."""
        snap = self.root / "tracking" / "metrics-2026.jsonl.bak.2026-08-11T2200"
        snap.write_text((self.root / "tracking" / "metrics-2026.jsonl").read_text(encoding="utf-8"),
                        encoding="utf-8")
        res = run("restore.py", root=self.root, now="2026-08-12T10:00:00")
        self.assertIn("старой раскладке", res.stdout,
                      "молчаливое «снимков нет» толкает откатиться на пустоту")


class RootsAreNamedTest(unittest.TestCase):
    """Скрипты обязаны называть, с какими корнями работали: подмену иначе не увидеть."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        (self.root / "me" / "tracking").mkdir(parents=True)
        (self.root / "me" / "config.json").write_text(
            json.dumps({"tz": "Europe/Moscow", "day_rollover": "05:00"}), encoding="utf-8")

    def tearDown(self):
        self.dir.cleanup()

    def test_doctor_prints_both_roots(self):
        res = run("doctor.py", root=self.root, me=self.root / "me", now="2026-08-12T10:00:00")
        self.assertIn(str(self.root / "me"), res.stdout, "не назвал, где искал личное")

    def test_doctor_says_when_time_is_forced(self):
        res = run("doctor.py", root=self.root, now="2026-08-12T10:00:00")
        self.assertIn("COACH_NOW", res.stdout,
                      "подменённое время склеивает дни — про это надо говорить вслух")


class ProsePathHygieneTest(unittest.TestCase):
    """Инструкции модели чаще написаны прозой, чем в бэктиках — страж обязан видеть и их.

    Первый страж смотрел только на бэктики и пропустил восемнадцать строк в procedures.md,
    шаблонах и манифесте установки. Модель читает прозу так же буквально.
    """

    import re as _re
    BARE = _re.compile(
        r"(?<![\w/`.-])(goals\.md|state\.md|open-loops\.md|decisions\.md|commitments\.md|"
        r"overrides\.md|config\.json|"
        r"(?:core|patterns|weekly|monthly|_archive)/(?:[A-Za-z0-9_*-]*\.(?:md|json|jsonl)|\*|YYYY|(?=\s|$))|"
        r"tracking/(?:daily/|metrics-|body-log))")

    ALLOWED = {
        # Правила и шаблоны фундамента — они и должны лежать в корне пака.
        "tracking/metrics-schema.md", "tracking/procedures.md",
        "weekly/TEMPLATE.md", "monthly/TEMPLATE.md", "tracking/daily/TEMPLATE.md",
        "tracking/metrics.template.jsonl",
    }

    def test_no_bare_personal_paths_in_prose(self):
        offenders = []
        for path in sorted(PACK.rglob("*.md")):
            if any(part in ("_archive", "__pycache__", "tests") for part in path.parts):
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                stripped = line.strip()
                if stripped.startswith(">") and "старая раскладка" in stripped:
                    continue
                for match in self.BARE.finditer(line):
                    token = match.group(1)
                    tail = line[match.start():match.start() + 40]
                    if any(allowed in tail for allowed in self.ALLOWED):
                        continue
                    if ".template." in tail or "TEMPLATE" in tail:
                        continue
                    # Строка, где путь уже развёрнут от me/, читается однозначно:
                    # `me/personal/     core/ (profile · drives)` — это его раскрытие.
                    if "me/" in line[:match.start()]:
                        continue
                    offenders.append(f"{path.relative_to(PACK)}:{number}  {tail.strip()[:60]}")
        self.assertEqual(offenders, [],
                         "личные пути прозой без префикса me/:\n" + "\n".join(offenders))
