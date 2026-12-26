from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from app.services.auto_runner import (
    AutoRunner,
    AutoRunLinkTask,
    assess_parallel_capacity,
    detect_browser_binary,
    detect_challenge_kind,
    detect_human_action_needed,
    is_results_page_ready,
)

GF_READY = (
    "Prices include required taxes + fees for 3 passengers.\n"
    "8:55 AM – 4:55 PM\nKLM\n6 hr\nPRG–IST\n1 stop\n858 kg CO2e\nCZK 18,532\nround trip\n"
    "CZK 20,784\nCZK 32,742\n"
)
SKY_READY = (
    "(Zkontrolováno 31 z 31 poskytovatelů)\n"
    "Možnost letu 1: 9 048 Kč za cestujícího. Celkem 27 143 Kč.\n"
)
SKY_STILL_SCANNING = (
    "(Zkontrolováno 12 z 31 poskytovatelů)\n"
    "Možnost letu 1: 9 048 Kč za cestujícího. Celkem 27 143 Kč.\n"
)
KIWI_READY = "Turkish Airlines 2h 45m Direct EUR 189\nPegasus 3h 10m Direct EUR 165\n"
EXPEDIA_READY = "Lufthansa 3h 15m Nonstop $245\nAustrian 4h 05m 1 stop $280\n"


class _FakePage:
    def __init__(self, steps: list[tuple[str, str]]) -> None:
        self.steps = steps
        self.idx = 0
        self.url = ""

    def goto(self, url: str, wait_until: str = "domcontentloaded", timeout: int = 30000) -> None:
        self.url = url

    def evaluate(self, _js: str) -> str:
        if not self.steps:
            return ""
        cur_url, cur_text = self.steps[min(self.idx, len(self.steps) - 1)]
        self.url = cur_url
        self.idx += 1
        return cur_text


class _FakeContext:
    def __init__(self, page: _FakePage) -> None:
        self.page = page
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _FakePW:
    def __init__(self) -> None:
        self.stopped = False

    def stop(self) -> None:
        self.stopped = True


def _wait_until(cond, timeout: float = 4.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if cond():
            return True
        time.sleep(0.05)
    return False


class TestAutoRunner(unittest.TestCase):
    def test_parallel_capacity_assessment(self) -> None:
        cap = assess_parallel_capacity(requested_max=3)
        self.assertGreaterEqual(cap["cpu_count"], 1)
        self.assertIn(cap["recommended_max_workers"], (1, 2, 3))
        self.assertEqual(cap["can_run_parallel_3"], cap["recommended_max_workers"] >= 3)

    def test_challenge_detection(self) -> None:
        kind, reason = detect_challenge_kind("Our systems have detected unusual traffic", "https://www.google.com/sorry/index")
        self.assertEqual(kind, "captcha")
        self.assertIsNotNone(reason)

        kind_c, reason_c = detect_challenge_kind("Before you continue to Google", "https://consent.google.com/m")
        self.assertEqual(kind_c, "consent")
        self.assertIsNotNone(reason_c)

        kind_cs, _ = detect_challenge_kind("Než budete pokračovat na Google\nPřijmout vše", "https://www.google.com/travel/flights")
        self.assertEqual(kind_cs, "consent")

        kind_exp, _ = detect_challenge_kind(
            "Show us your human side...\nWe can't tell if you're a human or a bot.\nYou have been blocked.",
            "https://www.expedia.com/Flights-Search",
            "Bot or Not?",
        )
        self.assertEqual(kind_exp, "captcha")

        kind_sky_cookie, _ = detect_challenge_kind("We value your privacy\nAccept all cookies", "https://www.skyscanner.cz", "", "Skyscanner")
        self.assertEqual(kind_sky_cookie, "consent")
        kind_kiwi_cookie, _ = detect_challenge_kind("Cookies on Kiwi.com\nCustomize\nAccept", "https://www.kiwi.com/en/", "", "Kiwi")
        self.assertEqual(kind_kiwi_cookie, "consent")
        # When real flights are already loaded, do not misclassify footer cookie text as blocking consent
        self.assertEqual(detect_challenge_kind(KIWI_READY + "\nWe use cookies", "https://www.kiwi.com/en/", "", "Kiwi"), (None, None))

        kind_google_login, _ = detect_challenge_kind(
            "Couldn't sign you in\nThis browser or app may not be secure.",
            "https://accounts.google.com/v3/signin/rejected?continue=https://www.google.com/travel/flights",
            "Couldn't sign you in",
            "Google Flights",
        )
        self.assertEqual(kind_google_login, "consent")

        self.assertIsNotNone(detect_human_action_needed("Please Press & Hold to verify you are human", "https://www.skyscanner.cz/sttc/px/captcha"))
        self.assertIsNone(detect_human_action_needed(GF_READY, "https://www.google.com/travel/flights"))

    def test_consent_pauses_even_when_auto_skip_captcha_true(self) -> None:
        page = _FakePage([
            ("https://www.skyscanner.cz", "We value your privacy\nAccept all cookies"),
            ("https://www.skyscanner.cz/transport/flights/prg/ist", SKY_READY),
        ])
        imported: list[str] = []
        with tempfile.TemporaryDirectory() as tmp:
            runner = AutoRunner(
                profile_dir=Path(tmp) / "profile",
                import_callback=lambda task, _t: (
                    imported.append(task.link_id)
                    or {"reconciliation": {"candidate_blocks_detected": 1, "parsed_offers_count": 1, "needs_review_count": 0}}
                ),
                mark_researched_callback=lambda _lid: None,
                session_factory=lambda _p: (_FakePW(), _FakeContext(page), page),
                ready_timeout_s=5.0,
                auto_skip_captcha=True,
                delay_min_s=0.0,
                delay_max_s=0.0,
            )
            task = AutoRunLinkTask("lnk_sky", "s1", "Skyscanner", "PRG", "IST", "2027-01-06", "2027-01-10", "A2", "https://www.skyscanner.cz/transport/flights/prg/ist/270106/270110/")
            runner.start([task], search_id="s1")
            self.assertTrue(_wait_until(lambda: runner.get_status()["state"] == "WAITING_FOR_HUMAN"))
            runner.resume_capture()
            self.assertTrue(_wait_until(lambda: not runner.get_status()["active"]))

        st = runner.get_status()
        self.assertEqual(st["state"], "COMPLETED")
        self.assertEqual(imported, ["lnk_sky"])

    def test_browser_binary_detection(self) -> None:
        info = detect_browser_binary()
        self.assertIn("name", info)
        self.assertIn("is_branded", info)
        self.assertIn(info["source"], ("system", "playwright"))

    def test_readiness_detection(self) -> None:
        self.assertTrue(is_results_page_ready("Google Flights", GF_READY))
        self.assertTrue(is_results_page_ready("Google Flights", "Nejlepší lety\n2 hod 45 min\nPRG–IST\n5 420 Kč"))
        # Skeleton header + tab price alone must NOT trigger premature capture
        self.assertFalse(
            is_results_page_ready(
                "Google Flights",
                "Best\nCheapest from CZK 7,276\nTop departing flights\nRanked based on price and convenience",
            )
        )
        self.assertFalse(is_results_page_ready("Google Flights", "Loading results\nCZK 18,532"))
        self.assertTrue(is_results_page_ready("Skyscanner", SKY_READY))
        self.assertFalse(is_results_page_ready("Skyscanner", SKY_STILL_SCANNING))
        self.assertTrue(is_results_page_ready("Kiwi", KIWI_READY))
        self.assertTrue(is_results_page_ready("Expedia", EXPEDIA_READY))

    def test_happy_path_imports_and_marks_researched(self) -> None:
        imported: list[tuple[str, str]] = []
        marked: list[str] = []
        fake_pw = _FakePW()
        fake_ctx = _FakeContext(_FakePage([("https://www.google.com/travel/flights", GF_READY)]))

        with tempfile.TemporaryDirectory() as tmp:
            runner = AutoRunner(
                profile_dir=Path(tmp) / "profile",
                import_callback=lambda task, text: (
                    imported.append((task.link_id, text))
                    or {"reconciliation": {"candidate_blocks_detected": 1, "parsed_offers_count": 3, "needs_review_count": 0}}
                ),
                mark_researched_callback=lambda lid: marked.append(lid),
                session_factory=lambda _p: (fake_pw, fake_ctx, fake_ctx.page),
                ready_timeout_s=5.0,
                delay_min_s=0.0,
                delay_max_s=0.0,
            )
            task = AutoRunLinkTask("lnk_1", "s1", "Google Flights", "PRG", "IST", "2027-01-06", "2027-01-10", "A2", "https://www.google.com/travel/flights")
            runner.start([task], search_id="s1", batch_label="Batch 1")
            self.assertTrue(_wait_until(lambda: not runner.get_status()["active"]))

        st = runner.get_status()
        self.assertEqual(st["state"], "COMPLETED")
        self.assertEqual(st["completed_links"], 1)
        self.assertEqual(st["total_offers_imported"], 3)
        self.assertEqual(marked, ["lnk_1"])
        self.assertTrue(fake_ctx.closed)
        self.assertTrue(fake_pw.stopped)

    def test_captcha_stops_entire_run_by_default(self) -> None:
        exp_cap = _FakePage([("https://www.expedia.com/Flights-Search", "Show us your human side... You have been blocked.")])
        gf_ok = _FakePage([("https://www.google.com/travel/flights", GF_READY)])
        exp_ctx = _FakeContext(exp_cap)
        imported: list[str] = []
        opened = []

        def fac(_p):
            idx = len(opened)
            opened.append("call")
            if idx == 0:
                return (_FakePW(), exp_ctx, exp_cap)
            return (_FakePW(), _FakeContext(gf_ok), gf_ok)

        with tempfile.TemporaryDirectory() as tmp:
            runner = AutoRunner(
                profile_dir=Path(tmp) / "profile",
                import_callback=lambda task, _text: (
                    imported.append(task.link_id)
                    or {"reconciliation": {"candidate_blocks_detected": 1, "parsed_offers_count": 2, "needs_review_count": 0}}
                ),
                mark_researched_callback=lambda _lid: None,
                session_factory=fac,
                ready_timeout_s=5.0,
                delay_min_s=0.0,
                delay_max_s=0.0,
            )
            t1 = AutoRunLinkTask("lnk_exp", "s1", "Expedia", "PRG", "PUJ", "2027-03-01", "2027-03-08", "A2", "https://www.expedia.com/Flights-Search")
            t2 = AutoRunLinkTask("lnk_gf", "s1", "Google Flights", "PRG", "PUJ", "2027-03-02", "2027-03-09", "A2", "https://www.google.com/travel/flights")
            runner.start([t1, t2], search_id="s1")
            self.assertTrue(_wait_until(lambda: runner.get_status()["state"] == "STOPPED_CAPTCHA"))
            # Browser remains open while paused on CAPTCHA until user chooses Skip or Stop
            self.assertFalse(exp_ctx.closed)
            self.assertEqual(runner.get_status()["blocked_source"], "Expedia")
            runner.stop()
            self.assertTrue(_wait_until(lambda: not runner.get_status()["active"]))

        st = runner.get_status()
        self.assertEqual(st["state"], "STOPPED_CAPTCHA")
        self.assertEqual(st["alert_kind"], "captcha")
        self.assertIsNotNone(st["human_reason"])
        self.assertEqual(imported, [])
        self.assertEqual(len(st["results"]), 1)
        self.assertEqual(st["results"][0]["status"], "CAPTCHA_STOPPED")

    def test_captcha_pause_skip_provider_continues_others(self) -> None:
        sky_cap = _FakePage([("https://www.skyscanner.cz/sttc/px/captcha", "Press & Hold to verify you are human")])
        gf_ok = _FakePage([("https://www.google.com/travel/flights", GF_READY)])
        imported: list[str] = []
        opened = []

        def fac(_p):
            idx = len(opened)
            opened.append("call")
            pg = sky_cap if idx == 0 else gf_ok
            return (_FakePW(), _FakeContext(pg), pg)

        with tempfile.TemporaryDirectory() as tmp:
            runner = AutoRunner(
                profile_dir=Path(tmp) / "profile",
                import_callback=lambda task, _text: (
                    imported.append(task.link_id)
                    or {"reconciliation": {"candidate_blocks_detected": 1, "parsed_offers_count": 2, "needs_review_count": 0}}
                ),
                mark_researched_callback=lambda _lid: None,
                session_factory=fac,
                ready_timeout_s=5.0,
                delay_min_s=0.0,
                delay_max_s=0.0,
            )
            t1 = AutoRunLinkTask("lnk_sky1", "s1", "Skyscanner", "PRG", "IST", "2027-02-09", "2027-02-11", "A2", "https://www.skyscanner.cz/transport/flights/prg/ist/270209/270211/")
            t2 = AutoRunLinkTask("lnk_sky2", "s1", "Skyscanner", "PRG", "IST", "2027-02-10", "2027-02-12", "A2", "https://www.skyscanner.cz/transport/flights/prg/ist/270210/270212/")
            t3 = AutoRunLinkTask("lnk_gf1", "s1", "Google Flights", "PRG", "IST", "2027-02-09", "2027-02-11", "A2", "https://www.google.com/travel/flights")
            runner.start([t1, t2, t3], search_id="s1")
            self.assertTrue(_wait_until(lambda: runner.get_status()["state"] == "STOPPED_CAPTCHA"))
            self.assertEqual(runner.get_status()["blocked_source"], "Skyscanner")
            runner.skip_provider()
            self.assertTrue(_wait_until(lambda: not runner.get_status()["active"], timeout=5.0))

        st = runner.get_status()
        self.assertEqual(st["state"], "COMPLETED")
        self.assertEqual(imported, ["lnk_gf1"])
        statuses = {r["link_id"]: r["status"] for r in st["results"]}
        self.assertEqual(statuses["lnk_sky1"], "AUTO_SKIPPED_CAPTCHA")
        self.assertEqual(statuses["lnk_sky2"], "AUTO_SKIPPED_COOLDOWN")
        self.assertEqual(statuses["lnk_gf1"], "IMPORTED")

    def test_captcha_auto_skips_when_stop_on_captcha_disabled(self) -> None:
        page = _FakePage([
            ("https://www.skyscanner.cz/captcha", "Press & Hold to verify you are human"),
            ("https://www.google.com/travel/flights", GF_READY),
        ])
        fake_pw = _FakePW()
        fake_ctx = _FakeContext(page)
        imported: list[str] = []

        with tempfile.TemporaryDirectory() as tmp:
            runner = AutoRunner(
                profile_dir=Path(tmp) / "profile",
                import_callback=lambda task, _text: (
                    imported.append(task.link_id)
                    or {"reconciliation": {"candidate_blocks_detected": 1, "parsed_offers_count": 2, "needs_review_count": 0}}
                ),
                mark_researched_callback=lambda _lid: None,
                session_factory=lambda _p: (fake_pw, fake_ctx, page),
                ready_timeout_s=5.0,
                auto_skip_captcha=True,
                stop_on_captcha=False,
                delay_min_s=0.0,
                delay_max_s=0.0,
            )
            t1 = AutoRunLinkTask("lnk_cap", "s1", "Skyscanner", "PRG", "PUJ", "2027-03-01", "2027-03-08", "A2", "https://www.skyscanner.cz/transport/flights/prg/puj/")
            t2 = AutoRunLinkTask("lnk_ok", "s1", "Google Flights", "PRG", "PUJ", "2027-03-02", "2027-03-09", "A2", "https://www.google.com/travel/flights")
            runner.start([t1, t2], search_id="s1")
            self.assertTrue(_wait_until(lambda: not runner.get_status()["active"]))

        st = runner.get_status()
        self.assertEqual(st["state"], "COMPLETED")
        self.assertEqual(st["captcha_skipped_links"], 1)
        self.assertEqual(st["skipped_links"], 1)
        self.assertEqual(st["completed_links"], 1)
        self.assertEqual(imported, ["lnk_ok"])
        self.assertEqual(st["results"][0]["status"], "AUTO_SKIPPED_CAPTCHA")

    def test_same_provider_delay_and_blocked_cooldown(self) -> None:
        pages = [
            _FakePage([("https://www.google.com/travel/flights", GF_READY)]),
            _FakePage([("https://www.google.com/travel/flights", GF_READY)]),
        ]
        idx_iter = iter(pages)
        imported: list[str] = []

        def _fac(_p):
            pg = next(idx_iter)
            return (_FakePW(), _FakeContext(pg), pg)

        with tempfile.TemporaryDirectory() as tmp:
            runner = AutoRunner(
                profile_dir=Path(tmp) / "profile",
                import_callback=lambda task, _text: (
                    imported.append(task.link_id)
                    or {"reconciliation": {"candidate_blocks_detected": 1, "parsed_offers_count": 1, "needs_review_count": 0}}
                ),
                mark_researched_callback=lambda _lid: None,
                session_factory=_fac,
                ready_timeout_s=5.0,
                delay_min_s=0.35,
                delay_max_s=0.35,
            )
            t1 = AutoRunLinkTask("lnk_1", "s1", "Google Flights", "PRG", "PUJ", "2027-03-01", "2027-03-08", "A2", "https://www.google.com/travel/flights")
            t2 = AutoRunLinkTask("lnk_2", "s1", "Google Flights", "PRG", "PUJ", "2027-03-02", "2027-03-09", "A2", "https://www.google.com/travel/flights")
            t0 = time.monotonic()
            runner.start([t1, t2], search_id="s1")
            self.assertTrue(_wait_until(lambda: not runner.get_status()["active"], timeout=6.0))
            elapsed = time.monotonic() - t0

        st = runner.get_status()
        self.assertEqual(st["state"], "COMPLETED")
        self.assertEqual(imported, ["lnk_1", "lnk_2"])
        self.assertGreaterEqual(elapsed, 0.3)

    def test_blocked_provider_skips_remaining_links_for_same_provider(self) -> None:
        exp_block = _FakePage([("https://www.expedia.com/Flights-Search", "Show us your human side... You have been blocked.")])
        gf_ok = _FakePage([("https://www.google.com/travel/flights", GF_READY)])
        page_map = {"Expedia": exp_block, "Google Flights": gf_ok}

        with tempfile.TemporaryDirectory() as tmp:
            # Assign distinct pages based on call order: Expedia #1 blocks, Google Flights #1 succeeds, Expedia #2 should skip without opening
            opened: list[str] = []
            def fac(_p):
                pg = exp_block if len(opened) == 0 else gf_ok
                opened.append("call")
                return (_FakePW(), _FakeContext(pg), pg)

            runner = AutoRunner(
                profile_dir=Path(tmp) / "profile",
                import_callback=lambda task, _text: {"reconciliation": {"candidate_blocks_detected": 1, "parsed_offers_count": 1, "needs_review_count": 0}},
                mark_researched_callback=lambda _lid: None,
                session_factory=fac,
                ready_timeout_s=5.0,
                stop_on_captcha=False,
                delay_min_s=0.0,
                delay_max_s=0.0,
            )
            tasks = [
                AutoRunLinkTask("e1", "s1", "Expedia", "PRG", "IST", "2027-03-01", "2027-03-08", "A2", "https://www.expedia.com/Flights-Search"),
                AutoRunLinkTask("e2", "s1", "Expedia", "PRG", "IST", "2027-03-02", "2027-03-09", "A2", "https://www.expedia.com/Flights-Search"),
                AutoRunLinkTask("g1", "s1", "Google Flights", "PRG", "IST", "2027-03-01", "2027-03-08", "A2", "https://www.google.com/travel/flights"),
            ]
            runner.start(tasks, search_id="s1")
            self.assertTrue(_wait_until(lambda: not runner.get_status()["active"], timeout=6.0))

        st = runner.get_status()
        self.assertEqual(st["completed_links"], 1)
        self.assertEqual(st["skipped_links"], 2)
        statuses = {r["link_id"]: r["status"] for r in st["results"]}
        self.assertEqual(statuses["e1"], "AUTO_SKIPPED_CAPTCHA")
        self.assertEqual(statuses["e2"], "AUTO_SKIPPED_COOLDOWN")
        self.assertEqual(statuses["g1"], "IMPORTED")

    def test_multi_provider_tasks_including_kiwi_and_expedia(self) -> None:
        pages = [
            _FakePage([("https://www.google.com/travel/flights", GF_READY)]),
            _FakePage([("https://www.kiwi.com/en/search/results/PRG/IST/2027-03-01/2027-03-08", KIWI_READY)]),
            _FakePage([("https://www.expedia.com/Flights-Search", EXPEDIA_READY)]),
        ]
        idx_iter = iter(pages)
        imported: list[str] = []

        def session_factory(_p):
            pg = next(idx_iter)
            return (_FakePW(), _FakeContext(pg), pg)

        with tempfile.TemporaryDirectory() as tmp:
            runner = AutoRunner(
                profile_dir=Path(tmp) / "profile",
                import_callback=lambda task, _text: (
                    imported.append(task.source)
                    or {"reconciliation": {"candidate_blocks_detected": 1, "parsed_offers_count": 2, "needs_review_count": 0}}
                ),
                mark_researched_callback=lambda _lid: None,
                session_factory=session_factory,
                ready_timeout_s=5.0,
                delay_min_s=0.0,
                delay_max_s=0.0,
            )
            tasks = [
                AutoRunLinkTask("l1", "s1", "Google Flights", "PRG", "IST", "2027-03-01", "2027-03-08", "A2", "https://www.google.com/travel/flights"),
                AutoRunLinkTask("l2", "s1", "Kiwi", "PRG", "IST", "2027-03-01", "2027-03-08", "A2", "https://www.kiwi.com/en/search/results/PRG/IST/2027-03-01/2027-03-08"),
                AutoRunLinkTask("l3", "s1", "Expedia", "PRG", "IST", "2027-03-01", "2027-03-08", "A2", "https://www.expedia.com/Flights-Search"),
            ]
            runner.start(tasks, search_id="s1")
            self.assertTrue(_wait_until(lambda: not runner.get_status()["active"], timeout=6.0))

        st = runner.get_status()
        self.assertEqual(st["state"], "COMPLETED")
        self.assertEqual(st["completed_links"], 3)
        self.assertEqual(set(imported), {"Google Flights", "Kiwi", "Expedia"})

    def test_captcha_pauses_when_auto_skip_disabled(self) -> None:
        page = _FakePage([
            ("https://www.skyscanner.cz/captcha", "Press & Hold to verify you are human"),
            ("https://www.skyscanner.cz/transport/flights/prg/ist", SKY_READY),
        ])
        fake_pw = _FakePW()
        fake_ctx = _FakeContext(page)
        imported: list[str] = []

        with tempfile.TemporaryDirectory() as tmp:
            runner = AutoRunner(
                profile_dir=Path(tmp) / "profile",
                import_callback=lambda task, _text: (
                    imported.append(task.link_id)
                    or {"reconciliation": {"candidate_blocks_detected": 1, "parsed_offers_count": 1, "needs_review_count": 0}}
                ),
                mark_researched_callback=lambda _lid: None,
                session_factory=lambda _p: (fake_pw, fake_ctx, page),
                ready_timeout_s=5.0,
                auto_skip_captcha=False,
                stop_on_captcha=False,
                delay_min_s=0.0,
                delay_max_s=0.0,
            )
            task = AutoRunLinkTask("lnk_sky", "s1", "Skyscanner", "PRG", "IST", "2027-01-06", "2027-01-10", "A2", "https://www.skyscanner.cz/transport/flights/prg/ist/270106/270110/")
            runner.start([task], search_id="s1")
            self.assertTrue(_wait_until(lambda: runner.get_status()["state"] == "WAITING_FOR_HUMAN"))
            self.assertIsNotNone(runner.get_status()["human_reason"])

            runner.resume_capture()
            self.assertTrue(_wait_until(lambda: not runner.get_status()["active"]))

        st = runner.get_status()
        self.assertEqual(st["state"], "COMPLETED")
        self.assertEqual(imported, ["lnk_sky"])

    def test_skip_and_non_https_blocked(self) -> None:
        page = _FakePage([("https://www.skyscanner.cz/captcha", "Verify you are human")])
        fake_pw = _FakePW()
        fake_ctx = _FakeContext(page)

        with tempfile.TemporaryDirectory() as tmp:
            runner = AutoRunner(
                profile_dir=Path(tmp) / "profile",
                import_callback=lambda _t, _txt: {"reconciliation": {"parsed_offers_count": 0}},
                mark_researched_callback=lambda _lid: None,
                session_factory=lambda _p: (fake_pw, fake_ctx, page),
                ready_timeout_s=5.0,
                auto_skip_captcha=False,
                stop_on_captcha=False,
                delay_min_s=0.0,
                delay_max_s=0.0,
            )
            bad = AutoRunLinkTask("lnk_bad", "s1", "Google Flights", "PRG", "IST", "2027-01-06", "2027-01-10", "A2", "javascript:alert(1)")
            cap = AutoRunLinkTask("lnk_cap", "s1", "Skyscanner", "PRG", "IST", "2027-01-06", "2027-01-10", "A2", "https://www.skyscanner.cz/transport/flights/prg/ist/270106/270110/")
            runner.start([bad, cap], search_id="s1")
            self.assertTrue(_wait_until(lambda: runner.get_status()["state"] == "WAITING_FOR_HUMAN"))
            runner.skip_current()
            self.assertTrue(_wait_until(lambda: not runner.get_status()["active"]))

        st = runner.get_status()
        self.assertEqual(st["failed_links"], 1)
        self.assertEqual(st["skipped_links"], 1)


if __name__ == "__main__":
    unittest.main()
