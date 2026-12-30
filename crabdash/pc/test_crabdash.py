"""python -m unittest      Uses temp folders only: no real settings, registry, log or COM port."""
import contextlib
import ctypes
import http.server
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import crabdash

NOW = time.mktime((2026, 12, 27, 15, 42, 0, 0, 0, -1))  # a Sunday, local time
HOUR, DAY = 3600, 86400


class TempFolder(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)


class Texts(unittest.TestCase):
    def test_countdown(self):
        for seconds, text in ((0, "now"), (59, "now"), (60, "1 min"), (14 * 60, "14 min"), (3599, "59 min"),
                              (3600, "1 h 0 min"), (2 * HOUR + 14 * 60 + 59, "2 h 14 min"),
                              (DAY - 1, "23 h 59 min"), (DAY, "1 d 0 h"), (5 * DAY + 5 * HOUR + 3599, "5 d 5 h")):
            self.assertEqual(crabdash.countdown(seconds), text)

    def test_moment(self):
        self.assertEqual(crabdash.moment(NOW), "Sun 15:42")
        self.assertEqual(crabdash.moment(time.mktime((2026, 12, 31, 9, 0, 0, 0, 0, -1))), "Thu 09:00")

    def test_free_disk(self):
        self.assertEqual(crabdash.free_disk_text(37.2 * crabdash.GIB), "37 GB free")
        self.assertEqual(crabdash.free_disk_text(999.4 * crabdash.GIB), "999 GB free")
        self.assertEqual(crabdash.free_disk_text(1229 * crabdash.GIB), "1.2 TB free")

    def test_free_ram(self):
        for gib, text in ((0.04, "0.0 GB free"), (2.84, "2.8 GB free"), (9.94, "9.9 GB free"), (9.96, "10 GB free"),
                          (11.4, "11 GB free")):
            self.assertEqual(crabdash.free_ram_text(gib * crabdash.GIB), text)


class Line(unittest.TestCase):
    def test_example_from_the_readme(self):
        meters = [("Claude", 18, 1, "resets~Fri 21:00"), ("Week", 26, 0, "ends in~5 d 5 h"), ("CPU", 48, 2, "3.9 GHz"),
                  ("RAM", 82, 2, "2.8 GB free"), ("GPU", 12, 2, "3D"), ("Disk", 3, 2, "37 GB free"),
                  ("CPU", 7, 2, ""), ("RAM", 31, 2, "11 GB free")]
        text = crabdash.line(NOW, meters)
        self.assertEqual(text, "CD2|15:42|Sun 27 Dec|Claude|18|1|resets~Fri 21:00|Week|26|0|ends in~5 d 5 h|"
                               "CPU|48|2|3.9 GHz|RAM|82|2|2.8 GB free|GPU|12|2|3D|Disk|3|2|37 GB free|"
                               "CPU|7|2||RAM|31|2|11 GB free|END")
        self.assertIn(text, (crabdash.HERE.parent / "README.md").read_text("utf-8"))

    def test_bad_text_keeps_36_fields(self):
        text = crabdash.line(NOW, [("|\nname 12345", 100, 4, "a|b\r\nç" + "x" * 40)] * 8)
        self.assertEqual(len(text.split("|")), 36)
        self.assertEqual(text.split("|")[3:7], ["name 12", "100", "4", "abc" + "x" * 20])
        self.assertTrue(text.isascii() and text.isprintable())
        self.assertLessEqual(len(text), 700)

    def test_list_from_the_readme(self):
        text = crabdash.list_line(1, "Herdr: 2 for you", "15:42", "", [(3, "LOGIN PAGE", "answer~2 min"),
                                                                       (2, "Weekly report", "done~14 min")])
        self.assertEqual(text, "CL2|1|Herdr: 2 for you|15:42||3|LOGIN PAGE|answer~2 min|2|Weekly report|done~14 min|END")
        self.assertIn(text, (crabdash.HERE.parent / "README.md").read_text("utf-8"))

    def test_the_longest_list(self):
        text = crabdash.list_line(2, "t" * 99, "c" * 99, "m" * 99, [(4, "ã|" * 99, "n" * 99)] * 5)
        self.assertEqual([len(field) for field in text.split("|")], [3, 1, 23, 15, 63] + [1, 79, 23] * 5 + [3])
        self.assertLessEqual(len(text), 700)
        self.assertTrue(text.isascii())

    def test_clean(self):
        text = crabdash.clean("\u2733 Preço \u2014 \u201cação\u201d 3\u00d72\u2026", 40)
        self.assertEqual(text, 'Preco - "acao" 3x2...')


class ClaudeNumbers(TempFolder):
    def session(self, name, ts, **windows):
        data = {window: {"used": used, "resets_at": resets_at} for window, (used, resets_at) in windows.items()}
        (self.folder / f"{name}.json").write_text(json.dumps({"ts": ts, "api": [1, 1], **data}))

    def read(self):
        return crabdash.Claude(self.folder).read(NOW)

    def test_no_data(self):
        nothing = [("Claude", -1, 0, "~no data yet"), ("Week", -1, 0, "~no data yet")]
        self.assertEqual(self.read(), nothing)
        self.assertEqual(crabdash.Claude(self.folder / "missing").read(NOW), nothing)

    def test_newest_open_window_wins(self):
        self.session("old", NOW - 500, five_hour=(10, NOW + HOUR), seven_day=(86.4, NOW + DAY))
        self.session("new", NOW - 100, five_hour=(36.2, NOW + HOUR))
        self.session("expired", NOW - 10, five_hour=(99, NOW - 1), seven_day=(99, NOW))
        (self.folder / "corrupt.json").write_text('{"ts": 1')
        (self.folder / "wrong.json").write_text('{"ts": 1e12, "five_hour": {"used": "x", "resets_at": null}}')
        self.assertEqual(self.read(), [("5-hour", 36, 1, "resets~1 h 0 min"), ("Weekly", 86, 3, "resets~Mon 15:42")])

    def test_plan_without_a_5_hour_limit(self):
        self.session("a", NOW - 100, seven_day=(18, NOW + 5 * DAY + 5.3 * HOUR))
        self.assertEqual(self.read(), [("Claude", 18, 1, "resets~Fri 21:00"), ("Week", 25, 0, "ends in~5 d 5 h")])
        self.session("a", NOW - 1800, seven_day=(99, NOW + 60))
        self.assertEqual(self.read(), [("Claude", 99, 4, "resets~Sun 15:43"), ("Week", 100, 0, "ends in~1 min")])
        self.session("a", NOW - 1801, seven_day=(99, NOW + 60))  # old numbers: no Claude colour, no alarm
        self.assertEqual(self.read(), [("Claude", 99, 0, "resets~Sun 15:43"), ("Week", 100, 0, "ends in~1 min")])

    def test_5_hour_limit_only(self):
        self.session("a", NOW, five_hour=(95, NOW + HOUR))
        self.assertEqual(self.read(), [("5-hour", 95, 4, "resets~1 h 0 min"), ("Weekly", -1, 0, "~no data yet")])

    def test_reads_again_only_after_a_change(self):
        self.session("a", NOW, five_hour=(10, NOW + HOUR))
        os.utime(self.folder, (time.time() - 10,) * 2)
        claude = crabdash.Claude(self.folder)
        claude.refresh()
        first = claude.sessions
        claude.refresh()
        self.assertIs(claude.sessions, first)
        self.session("new", NOW + 1, five_hour=(20, NOW + HOUR))
        os.replace(self.folder / "new.json", self.folder / "a.json")
        self.assertEqual(claude.read(NOW)[0][1], 20)

    def test_two_changes_with_the_same_time(self):
        self.session("a", NOW, five_hour=(10, NOW + HOUR))
        claude, changed = crabdash.Claude(self.folder), self.folder.stat().st_mtime_ns
        self.assertEqual(claude.read(NOW)[0][1], 10)
        self.session("a", NOW, five_hour=(20, NOW + HOUR))
        os.utime(self.folder, ns=(changed, changed))
        self.assertEqual(claude.read(NOW)[0][1], 20)

    def test_old_files_go_away(self):
        for name, age in (("old", 9), ("new", 7)):
            self.session(name, NOW)
            os.utime(self.folder / f"{name}.json", (NOW - age * DAY,) * 2)
        crabdash.delete_old_sessions(self.folder, NOW)
        self.assertEqual([path.name for path in self.folder.iterdir()], ["new.json"])


class FakePipe(io.BytesIO):
    """Herdr's core: first a message that nobody asked for, then the answer in two parts."""
    def __init__(self, terminals):
        super().__init__()
        answer = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"terminals": terminals}}).encode() + b"\n"
        self.parts = [b'{"jsonrpc":"2.0","method":"hello"}\n' + answer[:50], answer[50:]]

    def read(self, size):
        return self.parts.pop(0) if self.parts else b""


def terminal(state, minutes, tab, seen="1", address="t1", life="live", title="a title"):
    return {"address": address, "state": life, "status": state and {"app": "claude-code", "state": state}, "turn": 2,
            "status_ms": state and (time.time() - minutes * 60) * 1000, "title": title,  # a plain shell has null
            "labels": {"where": "Home / " + tab, "herdr.seen": seen}}


class HerdrPage(unittest.TestCase):
    def line(self, open_pipe):
        with mock.patch.object(crabdash, "open", open_pipe, create=True):
            return crabdash.make_lists()[0].line(0)

    def test_only_sessions_that_need_you(self):
        terminals = [terminal("done", 14, "Weekly report"), terminal("done", 5, "seen", seen="2"),
                     terminal("working", 1, "works"), terminal("idle", 1, "idle"), terminal(None, 1, "shell"),
                     terminal("blocked", 1, "other computer", address="server/t1"),
                     terminal("blocked", 1, "closed", life="finished"),
                     terminal("error", 200, "import / script"), terminal("blocked", 90, "LOGIN PAGE", seen="2"),
                     terminal("done", 3 * 1440, "1", title="\u2733 Fix the caf\u00e9 menu"),
                     terminal("blocked", 2, "newer question")]
        text = self.line(lambda *args, **kwargs: FakePipe(terminals))
        self.assertRegex(text, r"^CL2\|1\|Herdr: 5 for you\|\d\d:\d\d\|\|3\|newer question\|answer~2 min"
                               r"\|3\|LOGIN PAGE\|answer~1 h\|4\|import / script\|error~3 h"
                               r"\|2\|Weekly report\|done~14 min\|2\|Fix the cafe menu\|done~3 d\|END$")

    def test_no_session(self):
        text = self.line(lambda *args, **kwargs: FakePipe([]))
        self.assertRegex(text, r"^CL2\|1\|Herdr\|..:..\|No session needs you\.\|END$")

    def test_herdr_is_off(self):
        self.assertIn("|Herdr does not run.|END", self.line(mock.Mock(side_effect=FileNotFoundError)))
        self.assertIn("|Herdr does not answer.|END", self.line(mock.Mock(side_effect=OSError)))
        closed = FakePipe([])
        closed.parts = []
        self.assertIn("|Herdr does not answer.|END", self.line(lambda *args, **kwargs: closed))


class FakePaperclip(http.server.BaseHTTPRequestHandler):
    tasks, calls = [], []

    def do_GET(self):
        self.calls.append(self.path)
        good = self.headers["Authorization"] == "Bearer good-key"
        self.send_response(302 if self.path == "/moved" else 200 if good else 401)
        self.send_header("Location", "/api/agents/me")
        self.end_headers()
        if good:
            self.wfile.write(json.dumps(self.tasks if "/issues" in self.path else {"companyId": "c1"}).encode())

    def log_message(self, *args):
        pass


class PaperclipPage(TempFolder):
    def setUp(self):
        super().setUp()
        def task(status, hours, title):
            when = datetime.fromtimestamp(time.time() - hours * HOUR, timezone.utc)
            return {"status": status, "title": title, "updatedAt": when.strftime("%Y-%m-%dT%H:%M:%S.123Z")}
        FakePaperclip.tasks = [task("todo", 23.5, "Order paper"), task("backlog", 2900, "Ideas"),
                               task("in_progress", 0, "Photos"), task("blocked", 72.5, "Price list"),
                               task("in_review", 5.5, "Manual"), task("todo", 2.5, "Call the bank")]
        FakePaperclip.calls = []
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakePaperclip)
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}"
        patch = mock.patch.multiple(crabdash, DATA=self.folder, PAPERCLIP=self.folder / "paperclip.json")
        patch.start()
        self.addCleanup(patch.stop)

    def enter(self, key):
        with mock.patch("builtins.input", return_value=self.url), mock.patch("getpass.getpass", return_value=key), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            crabdash.paperclip()
        return output.getvalue()

    def test_key_and_page(self):
        page = crabdash.make_lists()[1]
        self.assertIn("|No key yet.~Run: python crabdash.py paperclip|END", page.line(0))
        with self.assertRaisesRegex(SystemExit, r"refuses the key\. Nothing saved\."):
            self.enter("bad-key")
        self.assertFalse(crabdash.PAPERCLIP.exists())
        self.assertEqual(self.enter(" good-key\n"), "Saved. Open tasks: 6.\n")

        page.next_read = 0
        self.assertRegex(page.line(0), r"^CL2\|2\|Paperclip: 6 open\|1/2   ..:..\|\|4\|Price list\|blocked~3 d"
                                       r"\|3\|Manual\|review~5 h\|2\|Photos\|doing~now"
                                       r"\|0\|Call the bank\|to do~2 h\|0\|Order paper\|to do~23 h\|END$")
        self.assertRegex(page.line(10), r"^CL2\|2\|Paperclip: 6 open\|2/2   ..:..\|\|0\|Ideas\|backlog~120 d\|END$")
        self.assertIn("|1/2 ", page.line(20))
        self.assertEqual(FakePaperclip.calls[-1], "/api/companies/c1/issues?view=compact&limit=1000"
                                                  "&status=blocked,in_review,in_progress,todo,backlog")
        self.assertEqual(len(FakePaperclip.calls), 4)  # one bad key, two for the good one, one for three lines

    def test_errors(self):
        good = {"url": self.url, "key": "good-key", "company": "c1"}
        for settings, path, text in ((good, "/moved", "error 302"),
                                     ({**good, "key": "bad\nkey"}, "/", "does not answer"),
                                     ({**good, "url": "http://127.0.0.1:9"}, "/", "does not answer")):
            with self.assertRaisesRegex(crabdash.Unavailable, text):
                crabdash.paperclip_get(settings, path)
        self.assertEqual(FakePaperclip.calls, ["/moved"])  # it did not follow the redirect


class Badges(unittest.TestCase):
    """The red circle on the icon of a list: how many rows the list has."""
    TASK = "todo", 0, "a task"

    def pages(self, *reads):
        return [crabdash.List(page, "Test", "open", "Nothing.", crabdash.TASK_STATES, read, every=30)
                for page, read in enumerate(reads, 1)]

    def test_example_from_the_readme(self):
        other = "done", 0, "not on the page"
        text = crabdash.badge_line(self.pages(lambda: [self.TASK, other] * 3, lambda: [self.TASK] * 12))
        self.assertEqual(text, "CB2||3|12|END")
        self.assertIn(text, (crabdash.HERE.parent / "README.md").read_text("utf-8"))

    def test_no_row_no_circle(self):
        no_key = mock.Mock(side_effect=crabdash.Unavailable("No key yet."))
        self.assertEqual(crabdash.badge_line(self.pages(lambda: [], no_key)), "CB2||||END")

    def test_three_characters_or_fewer(self):
        text = crabdash.badge_line(self.pages(lambda: [self.TASK] * 99, lambda: [self.TASK] * 100))
        self.assertEqual(text, "CB2||99|99+|END")

    def test_old_rows_do_not_count(self):
        pages = self.pages(lambda: [self.TASK], lambda: [self.TASK])
        self.assertEqual(crabdash.badge_line(pages), "CB2||1|1|END")
        pages[0].result = pages[0].result[0] - 61, *pages[0].result[1:]
        self.assertEqual(crabdash.badge_line(pages), "CB2|||1|END")


class SlowPage(unittest.TestCase):
    def page(self, read):
        return crabdash.List(1, "Test", "open", "Nothing.", crabdash.TASK_STATES, read, every=30)

    def test_a_slow_answer_does_not_stop_the_display(self):
        page = self.page(lambda: time.sleep(0.6) or [("todo", time.time(), "late")])
        start = time.monotonic()
        self.assertIn("|Waiting for Test...|END", page.line(0))
        self.assertLess(time.monotonic() - start, 0.5)
        page.thread.join()
        self.assertIn("Test: 1 open", page.line(0))
        page.result = page.result[0] - 61, *page.result[1:]  # an old list, for example from before the page was away
        self.assertIn("|Waiting for Test...|END", page.line(0))

    def test_an_unexpected_error(self):
        page = self.page(lambda: {}["missing"])
        with self.assertLogs("crabdash") as logs:
            self.assertIn("|Error: see crabdash.log|END", page.line(0))
            page.next_read = 0
            page.line(0)
        self.assertEqual(len(logs.records), 1)


class ServerNumbers(TempFolder):
    """A small Python program takes the place of ssh and of the server. Some shells keep the two spaces after "cpu"."""
    FIRST = "cpu  100 0 100 700 100 0 0 0 0 0 MemTotal: 16777216 kB MemAvailable: 12582912 kB"
    SECOND = "cpu 130 5 110 740 105 5 0 5 30 0 MemTotal: 16777216 kB MemAvailable: 2831155 kB"

    def setUp(self):
        super().setUp()
        patch = mock.patch.multiple(crabdash, SSH_CONFIG=self.folder / "config", states={})
        patch.start()
        self.addCleanup(patch.stop)

    def server(self, *rows, then="time.sleep(60)"):
        code = f"import time\nfor row in {rows}: print(row, flush=True)\n{then}"
        server = crabdash.Server(lambda: [sys.executable, "-c", code])
        self.addCleanup(server.close)
        return server

    def until(self, server, values):
        crabdash.wait_until(lambda: server.read() == values, 5)
        self.assertEqual(server.read(), values)

    def test_cpu_and_ram(self):
        with self.assertLogs("crabdash") as logs:
            self.until(self.server(self.FIRST), [(-1, ""), (25, "12 GB free")])  # the CPU needs two rows
            # Busy: 55 of the 100 ticks between the rows. The guest time (30) is a part of the user time.
            server = self.server(self.FIRST, self.SECOND)
            self.until(server, [(55, ""), (83, "2.7 GB free")])
        self.assertEqual([record.getMessage() for record in logs.records], ["Server: connected"])
        server.result = server.result[0] - 11, server.result[1]  # nothing came for 11 s
        self.assertEqual(server.read(), [(-1, "no answer"), (-1, "")])

    def test_a_cut_row(self):
        with self.assertLogs("crabdash"):
            server = self.server(self.FIRST, self.SECOND[:-9], self.SECOND[:-60])
            self.until(server, [(-1, ""), (25, "12 GB free")])
            time.sleep(0.3)
        self.assertEqual(server.read(), [(-1, ""), (25, "12 GB free")])

    def test_a_new_connection_after_a_bad_one(self):
        with mock.patch.object(crabdash.Server, "RETRY", 0.05), self.assertLogs("crabdash") as logs:
            flag = str(self.folder / "second")
            server = self.server("banner", then=f"import os, sys\nif os.path.exists({flag!r}): print({self.FIRST!r}, "
                                                f"flush=True); time.sleep(60)\nopen({flag!r}, 'w')")
            self.until(server, [(-1, ""), (25, "12 GB free")])
        self.assertEqual([record.getMessage() for record in logs.records], ["Server: no answer", "Server: connected"])

    def test_close_ends_ssh(self):
        with self.assertLogs("crabdash"):
            server = self.server(self.FIRST)
            self.until(server, [(-1, ""), (25, "12 GB free")])
        server.close()
        self.assertIsNotNone(server.process.poll())
        self.assertFalse(server.thread.is_alive())

    def test_close_while_ssh_starts(self):
        starts, popen = threading.Event(), subprocess.Popen

        def slow_popen(*args, **options):
            starts.set()
            time.sleep(0.3)
            return popen(*args, **options)
        with mock.patch.object(subprocess, "Popen", slow_popen):
            server = self.server()
            starts.wait(5)
            server.close()
        self.assertIsNotNone(server.process.poll())
        self.assertFalse(server.thread.is_alive())

    def test_only_a_server_that_ssh_knows(self):
        self.assertIsNone(crabdash.ssh_command())
        crabdash.SSH_CONFIG.write_text("Host crabdash-server2 other\n  HostName crabdash-server\n#Host crabdash-server\n")
        self.assertIsNone(crabdash.ssh_command())
        with self.assertLogs("crabdash") as logs:
            server = crabdash.Server()
            self.addCleanup(server.close)
            self.until(server, [(-1, "not set up"), (-1, "")])
        self.assertEqual(logs.records[0].getMessage(), "Server: not set up")
        crabdash.SSH_CONFIG.write_text("Host a\n\nhost b crabdash-server\n  User x\n")
        *options, script = crabdash.ssh_command()
        self.assertIn("crabdash-server", options)
        # The README limits the key to this command.
        self.assertIn(f'restrict,command="{script}" ssh-ed25519', (crabdash.HERE.parent / "README.md").read_text("utf-8"))


class Gpu(unittest.TestCase):
    def test_busiest_engine(self):
        def name(pid, engine, kind):
            return f"pid_{pid}_luid_0x0_0xABC_phys_0_eng_{engine}_engtype_{kind}"
        busiest = crabdash.busiest_engine
        self.assertEqual(busiest([(name(1, 0, "3D"), 20.0), (name(2, 0, "3D"), 21.4), (name(1, 1, "3D"), 30.0),
                                  (name(1, 5, "VideoDecode"), 41.0)]), (41, "3D"))
        self.assertEqual(busiest([(name(1, 5, "VideoDecode"), 7), (name(1, 0, "3D"), 2)]), (7, "Video"))
        self.assertEqual(busiest([(name(1, 3, "Compute_0"), 80), (name(2, 3, "Compute_0"), 80)]), (100, "Compute"))
        self.assertEqual(busiest([(name(1, 0, "3D"), 0.2)]), (0, ""))
        self.assertEqual(busiest([]), (-1, ""))


class StatusLine(TempFolder):
    def call(self, stdin):
        result = subprocess.run([sys._base_executable, "-I", "-S", crabdash.HERE / "statusline.py"], input=stdin,
                                capture_output=True, env={**os.environ, "LOCALAPPDATA": str(self.folder)},
                                creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        return result.stdout.decode("utf-8")

    def answer(self, used, ms, session="abc-1", **more):
        return self.call(json.dumps({
            "session_id": session, "cost": {"total_api_duration_ms": ms, "total_cost_usd": ms / 1000},
            "context_window": {"used_percentage": 43},
            "rate_limits": {"five_hour": {"used_percentage": used, "resets_at": time.time() + HOUR + 30},
                            "seven_day": {"used_percentage": 51.2, "resets_at": time.time() + DAY / 2}},
            **more}).encode())

    def files(self):
        return [path.name for path in self.folder.rglob("*.*")]

    def test_writes_only_after_a_new_answer(self):
        folder = self.folder / "crabdash" / "sessions"
        self.assertEqual(self.answer(36.2, 100), "5h 36% · week 51% · context 43%\n")
        self.assertEqual(crabdash.Claude(folder).read(time.time())[0], ("5-hour", 36, 1, "resets~1 h 0 min"))
        first = (folder / "abc-1.json").read_text()
        self.answer(99, 100)
        self.assertEqual((folder / "abc-1.json").read_text(), first)
        self.answer(40, 200)
        self.assertEqual(crabdash.Claude(folder).read(time.time())[0][1], 40)
        self.assertEqual(self.files(), ["abc-1.json"])

    def test_no_limits(self):  # an API key, or a resumed session before its next answer
        self.answer(36, 100)
        path = self.folder / "crabdash" / "sessions" / "abc-1.json"
        before = path.read_text()
        self.assertEqual(self.answer(1, 200, rate_limits=None), "context 43%\n")
        self.assertEqual(path.read_text(), before)

    def test_nothing_to_save(self):
        self.assertEqual(self.call(b"{bad json"), "")
        self.assertEqual(self.call(b"[]"), "")
        self.answer(36, 100, session="../../evil")
        self.answer(36, 0)  # the session has no answer yet
        self.assertEqual(self.files(), [])


class FakePort:
    def __init__(self, reply=b"", taps={}):
        self.reply, self.input, self.sent, self.broken, self.closed = reply, b"\xff\xfeets Jul 29\r\n", [], False, False
        self.taps = taps  # {number of lines sent: the finger's tap after them}

    def read(self, size):
        if self.broken:
            raise OSError("cable out")
        data, self.input = self.input, b""
        return data

    def write(self, data):
        if self.broken:
            raise OSError("cable out")
        self.sent.append(data)
        if data == b"?\n":
            self.input += self.reply
        self.input += self.taps.get(len(self.sent), b"")

    def close(self):
        self.closed = True


class Taps(unittest.TestCase):
    def test_an_icon_opens_its_page(self):
        for y, page in ((-5, 0), (0, 0), (79, 0), (80, 1), (159, 1), (160, 2), (239, 2), (260, 2)):
            for x in (-4, 20, 47):  # the bar is 40 dots wide, and a finger is wide too
                self.assertEqual(crabdash.page_after((x, y), 1), page, (x, y))

    def test_another_place_shows_the_next_page(self):
        self.assertEqual([crabdash.page_after((48, 20), page) for page in (0, 1, 2)], [1, 2, 0])


class UsbLink(unittest.TestCase):
    def setUp(self):
        self.now, self.ports, self.opened = 100, {}, []
        self.link = crabdash.Link(lambda: list(self.ports), self.open, lambda: self.now)

    def open(self, device):
        self.opened.append((self.now, device))
        if self.ports[device] is None:
            raise OSError("busy")
        return self.ports[device]

    def seconds(self, count):
        for _ in range(count):
            self.now += 1
            if self.link.poll():
                self.link.send("data")

    def test_handshake_lost_cable_and_recovery(self):
        port = self.ports["COM5"] = FakePort(b"CRABDASH 2\n")
        with self.assertLogs("crabdash") as logs:
            self.seconds(3)
            self.assertEqual(port.sent, [b"?\n", b"data\n", b"data\n"])
            port.broken = True
            self.seconds(1)
            self.assertTrue(port.closed)
            self.ports.clear()
            self.seconds(1000)
            port = self.ports["COM6"] = FakePort(b"CRABDASH 2\n")
            self.seconds(5)
            self.assertEqual(port.sent[-1], b"data\n")
        self.assertEqual([record.getMessage() for record in logs.records],
                         ["connected: COM5", "lost: COM5 (cable out)", "connected: COM6"])

    def test_tap(self):
        port = self.ports["COM5"] = FakePort(b"CRABDASH 2\n")
        with self.assertLogs("crabdash"):
            self.seconds(2)
        for data, tap in ((b"", None), (b"TAP 2", None), (b"0 140\r", None), (b"\nCRA", (20, 140)),
                          (b"BDASH 2\r\n", None), (b"TAP -3 7\nTAP\nTAP x 1\n", (-3, 7))):
            port.input, self.link.tap = data, None
            self.seconds(1)
            self.assertEqual(self.link.tap, tap, data)

    def test_wrong_device_waits_30_seconds(self):
        self.wrong_device(b"hello\n")

    def test_old_firmware_is_a_wrong_device(self):
        self.wrong_device(b"CRABDASH 1\n")

    def wrong_device(self, reply):
        port = self.ports["COM5"] = FakePort(reply)
        with self.assertLogs("crabdash") as logs:
            self.seconds(120)
        self.assertEqual(set(port.sent), {b"?\n"})
        times = [when for when, _ in self.opened]
        self.assertTrue(all(b - a >= 35 for a, b in zip(times, times[1:])), times)
        self.assertGreater(len(times), 2)
        self.assertEqual(len(logs.records), 1)

    def test_a_busy_port_does_not_block_another(self):
        self.ports.update(COM3=None, COM4=FakePort(), COM5=FakePort(b"CRABDASH 2\n"))
        with self.assertLogs("crabdash"):
            self.seconds(12)
        self.assertEqual(self.ports["COM5"].sent[-1], b"data\n")


class Settings(TempFolder):
    def edit(self, add):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            crabdash.set_status_line(self.folder / "settings.json", add)
        return output.getvalue()

    def test_add_and_remove(self):
        path, backup = self.folder / "settings.json", self.folder / "settings.json.before-crabdash"
        before = '{"z": {"b": 1, "a": "ação"}, "hooks": []}'
        path.write_text(before, "utf-8")
        self.edit(add=True)
        settings = json.loads(path.read_text("utf-8"))
        self.assertEqual(list(settings), ["z", "hooks", "statusLine"])
        self.assertEqual(settings["statusLine"], {"type": "command", "command": crabdash.status_command()})
        self.assertIn("ação", path.read_text("utf-8"))
        self.assertEqual(backup.read_text("utf-8"), before)

        self.assertIn("installed already", self.edit(add=True))
        self.edit(add=False)
        self.assertEqual(json.loads(path.read_text("utf-8")), json.loads(before))
        path.write_text('{"new": 1}')
        self.edit(add=True)
        self.assertEqual(backup.read_text("utf-8"), before)
        self.assertEqual(len(list(self.folder.iterdir())), 2)

    def test_foreign_or_broken_settings_stay(self):
        path = self.folder / "settings.json"
        for text in ('{"statusLine": {"type": "command", "command": "other.sh"}}', '{"statusLine": null}', "{broken"):
            path.write_text(text)
            self.assertIn("Nothing changed", self.edit(add=True))
            self.assertIn("Nothing changed", self.edit(add=False))
            self.assertEqual(path.read_text(), text)
        self.assertEqual(len(list(self.folder.iterdir())), 1)

    def test_no_settings_file(self):
        self.edit(add=True)
        self.assertEqual(list(json.loads((self.folder / "settings.json").read_text())), ["statusLine"])

    def test_command_quotes(self):
        self.assertEqual(crabdash.status_command(r"C:\Py\python.exe", r"C:\my dir\statusline.py"),
                         'C:/Py/python.exe -I -S "C:/my dir/statusline.py"')


def run_with_a_fake_display(folder):
    """The real loop in a child process, with its own names and folder. The first two lines fail."""
    crabdash.MUTEX, crabdash.STOP_EVENT = r"Local\CrabDashTest", r"Local\CrabDashTestStop"
    crabdash.DATA, crabdash.SESSIONS, crabdash.PAPERCLIP = (Path(folder) / name for name in ("", "sessions", "no.json"))
    crabdash.SSH_CONFIG = Path(folder) / "no-config"
    crabdash.herdr_terminals = lambda: [terminal("blocked", 1, "a question")]
    taps = {2: b"TAP 200 120\r\n", 3: b"TAP 20 200\r\n", 4: b"TAP 20 120\r\n", 5: b"TAP 20 40\r\n"}
    port, link, calls = FakePort(b"CRABDASH 2\n", taps), crabdash.Link, []
    real_line = crabdash.current_line

    def current_line(*args):
        calls.append(1)
        return real_line(*args) if len(calls) > 2 else {}["missing"]
    crabdash.current_line = current_line
    crabdash.Claude = lambda claude=crabdash.Claude: claude(crabdash.SESSIONS)
    crabdash.Link = lambda: link(lambda: ["COM5"], lambda device: port)
    crabdash.run()
    print(port.closed, b"".join(port.sent).decode())


class Launch(unittest.TestCase):
    """The shell of an agent can hold its programs in a job object. When the agent closes, Windows ends the whole job."""
    MAY_LEAVE, ENDS_ITS_PROGRAMS = 0x800, 0x2000

    def launch_in_a_job(self, limits):
        """Starts a program from a job, then closes the job: (what `launch` printed, does the program still run?)."""
        kernel32, handle = ctypes.WinDLL("kernel32"), ctypes.c_void_p
        kernel32.CreateJobObjectW.restype = kernel32.OpenProcess.restype = handle
        job, info = handle(kernel32.CreateJobObjectW(None, None)), ctypes.create_string_buffer(144)
        struct.pack_into("<I", info, 16, limits)
        self.assertTrue(kernel32.SetInformationJobObject(job, 9, info, 144))
        code = ("import sys, crabdash; input(); "
                "print(crabdash.launch([sys.executable, '-c', 'import time; time.sleep(30)']).pid, flush=True); input()")
        # The python.exe of a venv is only a starter, with a job of its own.
        shell = subprocess.Popen([sys._base_executable, "-B", "-c", code], cwd=crabdash.HERE, stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
        with shell:
            self.assertTrue(kernel32.AssignProcessToJobObject(job, handle(int(shell._handle))))
            shell.stdin.write("\n")
            shell.stdin.flush()
            printed = []
            while not (row := shell.stdout.readline().strip()).isdigit():
                self.assertTrue(row, "the shell ended")
                printed.append(row)
            program = handle(kernel32.OpenProcess(0x100001, False, int(row)))  # SYNCHRONIZE, PROCESS_TERMINATE
            kernel32.CloseHandle(job)
            shell.wait(10)
        runs = kernel32.WaitForSingleObject(program, 1000) == 258  # WAIT_TIMEOUT
        kernel32.TerminateProcess(program, 0)
        kernel32.CloseHandle(program)
        return printed, runs

    def test_the_program_stays_when_the_job_ends(self):
        self.assertEqual(self.launch_in_a_job(self.ENDS_ITS_PROGRAMS | self.MAY_LEAVE), ([], True))

    def test_a_job_that_lets_no_program_leave(self):
        printed, runs = self.launch_in_a_job(self.ENDS_ITS_PROGRAMS)
        self.assertEqual((printed, runs), (["Program: it ends together with this terminal."], False))


class Program(TempFolder):
    def start(self):
        code = f"import test_crabdash; test_crabdash.run_with_a_fake_display({str(self.folder)!r})"
        return subprocess.Popen([sys.executable, "-B", "-c", code], cwd=crabdash.HERE, stdout=subprocess.PIPE,
                                text=True, creationflags=subprocess.CREATE_NO_WINDOW)

    def test_run_and_stop(self):
        names = {"MUTEX": r"Local\CrabDashTest", "STOP_EVENT": r"Local\CrabDashTestStop"}
        with mock.patch.multiple(crabdash, **names), contextlib.redirect_stdout(io.StringIO()) as output:
            crabdash.stop()
            first = self.start()
            self.assertTrue(crabdash.wait_until(crabdash.is_running))
            time.sleep(5.5)
            self.assertIn("runs already", self.start().communicate(timeout=10)[0])
            crabdash.stop()
            self.assertFalse(crabdash.is_running())
        self.assertEqual(output.getvalue(), "CrabDash does not run.\nCrabDash stopped.\n")
        sent = first.communicate(timeout=10)[0]
        hello, *rows = sent.strip().splitlines()
        self.assertEqual((hello, set(rows[::2])), ("True ?", {"CB2||1||END"}), sent)  # the circles, before each page
        rows = rows[1::2]
        # A tap on the page: the next one. Then three taps on the icons: the last page, the one before it, the first.
        self.assertEqual([row[:11] for row in rows[1:4]], ["CL2|1|Herdr", "CL2|2|Paper", "CL2|1|Herdr"], sent)
        self.assertTrue(all(row.startswith("CD2|") and row.endswith("|CPU|-1|2|not set up|RAM|-1|2||END")
                            for row in [rows[0], *rows[4:]]), sent)
        self.assertGreaterEqual(len(rows), 6)
        text = (self.folder / "crabdash.log").read_text("utf-8")
        for part in ("connected: COM5", "KeyError: 'missing'", "tap at 200,120", "Paperclip: No key yet.", "Herdr: ok"):
            self.assertEqual(text.count(part), 1, (part, text))


class Smoke(unittest.TestCase):
    def test_real_metrics(self):
        metrics = crabdash.Metrics()
        time.sleep(0.5)
        sample = metrics.sample()
        self.assertEqual(len(sample), 4)
        for load, text in sample:
            self.assertTrue(-1 <= load <= 100, sample)
            self.assertIsInstance(text, str)

    def test_a_missing_counter_gives_no_data(self):
        metrics = crabdash.Metrics()
        metrics.counters = crabdash.Counters(r"\No Such Object(*)\Nothing")
        cpu, ram, gpu, disk = metrics.sample()
        self.assertEqual((cpu[1], gpu, disk), ("", (-1, ""), (-1, "")))


if __name__ == "__main__":
    unittest.main()
