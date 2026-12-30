"""CrabDash, PC side: sends one page to the USB display each second. The pages: Claude's usage limits with the load of
the PC and of a server, Herdr's sessions that need you, Paperclip's open tasks. A red circle on the icon of a list tells
how many rows it has. The display tells where the finger taps: on an icon (that page) or on another place (the next
page).

python crabdash.py [run | once | start | stop | install | uninstall | paperclip]      The line formats: ../README.md
"""
import contextlib
import ctypes
import getpass
import http.client
import json
import logging
import logging.handlers
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import unicodedata
import winreg
from ctypes import wintypes
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ["LOCALAPPDATA"]) / "crabdash"
SESSIONS = DATA / "sessions"
PAPERCLIP = DATA / "paperclip.json"
HERDR = rf"\\.\pipe\herdr-core-{getpass.getuser()}-default.sock"
SSH = Path(os.environ["SystemRoot"]) / "System32" / "OpenSSH" / "ssh.exe"
SSH_CONFIG = Path.home() / ".ssh" / "config"
SERVER = "crabdash-server"  # the Host in SSH_CONFIG
SETTINGS = (Path.home() / ".claude" / "settings.json").resolve()
PYTHONW = HERE / ".venv" / "Scripts" / "pythonw.exe"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
MUTEX, STOP_EVENT = r"Local\CrabDash", r"Local\CrabDashStop"
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
GIB = 1024 ** 3
PAGES = 3  # the icons in the display's bar: the dashboard and the two lists
BAR = 48  # a tap left of this dot is for the bar, which is 40 dots wide. The rest is for a wide finger
NO_DATA = (-1, "")
GREY, CLAUDE, PC, WARNING, CRITICAL = range(5)  # the display's colours: grey, orange, blue, amber, red
SESSION_STATES = {"blocked": ("answer", WARNING), "error": ("error", CRITICAL), "done": ("done", PC)}
TASK_STATES = {"blocked": ("blocked", CRITICAL), "in_review": ("review", WARNING), "in_progress": ("doing", PC),
               "todo": ("to do", GREY), "backlog": ("backlog", GREY)}
DAY = 24 * 3600

log = logging.getLogger("crabdash")
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
pdh = ctypes.WinDLL("pdh")
for name in ("CreateMutexW", "OpenMutexW", "CreateEventW", "OpenEventW"):
    getattr(kernel32, name).restype = wintypes.HANDLE
for name in ("SetEvent", "CloseHandle"):
    getattr(kernel32, name).argtypes = [wintypes.HANDLE]
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]


# ---------------------------------------------------------------- PC metrics

class MemoryStatus(ctypes.Structure):
    _fields_ = [("length", wintypes.DWORD), ("load", wintypes.DWORD), ("total", ctypes.c_uint64),
                ("free", ctypes.c_uint64), ("other", ctypes.c_uint64 * 5)]


class CounterItem(ctypes.Structure):  # PDH_FMT_COUNTERVALUE_ITEM_W
    _fields_ = [("name", wintypes.LPWSTR), ("status", wintypes.DWORD), ("value", ctypes.c_double)]


class Counters:
    """Windows performance counters by their English names (the normal names depend on the Windows language)."""
    FORMAT = 0x200 | 0x8000  # PDH_FMT_DOUBLE | PDH_FMT_NOCAP100

    def __init__(self, *paths):
        self.missing, self.handles, self.retry_at = list(paths), {}, 0
        self.query = wintypes.HANDLE()
        pdh.PdhOpenQueryW(None, None, ctypes.byref(self.query))
        self.collect()

    def collect(self):
        # Right after the Windows logon a counter may not exist yet, so try the missing ones again each minute.
        if self.missing and time.monotonic() >= self.retry_at:
            self.retry_at = time.monotonic() + 60
            for path in self.missing[:]:
                handle = wintypes.HANDLE()
                if pdh.PdhAddEnglishCounterW(self.query, path, None, ctypes.byref(handle)) == 0:
                    self.handles[path] = handle
                    self.missing.remove(path)
        pdh.PdhCollectQueryData(self.query)

    def values(self, path):
        """[(instance name, value)] without the instances that have no valid value (status above 1)."""
        size, count = wintypes.DWORD(), wintypes.DWORD()
        args = self.handles.get(path), self.FORMAT, ctypes.byref(size), ctypes.byref(count)
        pdh.PdhGetFormattedCounterArrayW(*args, None)  # gives the size
        buffer = ctypes.create_string_buffer(size.value)
        if not size.value or pdh.PdhGetFormattedCounterArrayW(*args, buffer):
            raise OSError(f"no values for {path}")
        items = ctypes.cast(buffer, ctypes.POINTER(CounterItem))
        return [(items[i].name, items[i].value) for i in range(count.value) if items[i].status <= 1]

    def value(self, path):
        values = self.values(path)
        if not values:
            raise OSError(f"no value for {path}")
        return values[0][1]


def percent(value):
    return max(0, min(100, round(value)))


def severity(load, normal):
    return CRITICAL if load >= 95 else WARNING if load >= 85 else normal


def busiest_engine(instances):
    """Task Manager's GPU number: add the processes for each engine, then take the busiest engine."""
    engines = {}
    for name, value in instances:
        engine = re.sub(r"^pid_\d+_", "", name)
        engines[engine] = engines.get(engine, 0) + value
    if not engines:
        return NO_DATA
    engine = max(engines, key=engines.get)
    load = percent(engines[engine])
    kind = re.sub(r"_\d+$", "", engine.partition("engtype_")[2])
    kind = re.sub(r"(?<=[a-z])[A-Z].*", "", kind)  # VideoDecode -> Video: the display has little room
    return load, kind if load else ""


def free_ram_text(free):
    gib = free / GIB
    return f"{gib:.1f} GB free" if gib < 9.95 else f"{gib:.0f} GB free"


def free_disk_text(free):
    gib = round(free / GIB)
    return f"{gib} GB free" if gib < 1000 else f"{free / GIB / 1024:.1f} TB free"


class Metrics:
    GPU = r"\GPU Engine(*)\Utilization Percentage"
    IDLE = r"\PhysicalDisk(_Total)\% Idle Time"
    SPEED = r"\Processor Information(_Total)\% Processor Performance"
    BASE = r"\Processor Information(_Total)\Processor Frequency"

    def __init__(self):
        self.counters = Counters(self.GPU, self.IDLE, self.SPEED, self.BASE)
        self.times = self.cpu_times()

    def sample(self):
        """[(percentage, text)] for CPU, RAM, GPU and disk, since the last call."""
        self.counters.collect()
        result = []
        for metric in (self.cpu, self.ram, self.gpu, self.disk):
            try:
                result.append(metric())
            except OSError:
                result.append(NO_DATA)
        return result

    @staticmethod
    def cpu_times():
        idle, kernel, user = ctypes.c_uint64(), ctypes.c_uint64(), ctypes.c_uint64()
        kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        return idle.value, kernel.value + user.value  # the kernel time includes the idle time

    def cpu(self):
        (idle0, total0), (idle1, total1) = self.times, self.cpu_times()
        self.times = idle1, total1
        load = percent(100 - 100 * (idle1 - idle0) / (total1 - total0)) if total1 > total0 else -1
        try:
            ghz = self.counters.value(self.SPEED) * self.counters.value(self.BASE) / 100 / 1000
        except OSError:
            return load, ""
        return load, f"{ghz:.1f} GHz"

    def ram(self):
        status = MemoryStatus(length=ctypes.sizeof(MemoryStatus))
        if not kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return NO_DATA
        return status.load, free_ram_text(status.free)

    def gpu(self):
        return busiest_engine(self.counters.values(self.GPU))

    def disk(self):
        load = percent(100 - self.counters.value(self.IDLE))
        return load, free_disk_text(shutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\").free)


# ---------------------------------------------------------------- the server

def ssh_command():
    """The command that keeps sending the server's counters. None: SSH_CONFIG has no Host with the name SERVER."""
    try:
        hosts = re.findall(r"(?im)^[ \t]*Host[ \t]+(.+)", SSH_CONFIG.read_text("utf-8", errors="replace"))
    except OSError:
        return None
    if SERVER not in " ".join(hosts).split():
        return None
    script = ("while read -r cpu < /proc/stat && echo $cpu $(grep -E '^Mem(Total|Available)' /proc/meminfo); "
              "do sleep 2; done")
    return [SSH, "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=15",
            "-o", "ServerAliveCountMax=3", SERVER, script]


class Server:
    """CPU and RAM of a Linux server, over one SSH connection that stays open. Each 2 s the server sends one row: the first
    line of /proc/stat, MemTotal and MemAvailable."""
    RETRY = 30  # seconds until the next connection
    ROW = re.compile(rb"cpu((?: +\d+){8,}) MemTotal: (\d+) kB MemAvailable: (\d+) kB\s*")

    def __init__(self, command=None):
        self.command = command or ssh_command
        self.problem, self.result, self.process = "", (float("-inf"), []), None
        self.closing = threading.Event()
        self.thread = threading.Thread(target=self.follow, daemon=True)
        self.thread.start()

    def read(self):
        """[(percentage, text)] for CPU and RAM."""
        read_at, values = self.result
        return values if time.monotonic() - read_at < 10 else [(-1, self.problem), NO_DATA]

    def follow(self):
        wait = 0
        while not self.closing.wait(wait):
            wait = self.RETRY
            try:
                command = self.command()
                self.problem = "no answer" if command else "not set up"
                if command:
                    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                          stderr=subprocess.DEVNULL,
                                          creationflags=subprocess.CREATE_NO_WINDOW) as self.process:
                        try:
                            if not self.closing.is_set():
                                self.follow_rows(self.process.stdout)
                        finally:
                            self.process.kill()
            except Exception as error:
                log_once(error)
            if not self.closing.is_set():
                log_change("Server", self.problem)

    def follow_rows(self, rows):
        before = None
        for row in rows:
            if self.closing.is_set():
                return
            row = self.ROW.fullmatch(row)
            if not row:  # for example a text of the server's shell
                continue
            ticks, total, free = [int(tick) for tick in row[1].split()], int(row[2]), int(row[3])
            idle, ticks = ticks[3] + ticks[4], sum(ticks[:8])  # idle and iowait. The guest times are in the user times
            load = percent(100 - 100 * (idle - before[0]) / (ticks - before[1])) if before and ticks > before[1] else -1
            before = idle, ticks
            ram = percent(100 - 100 * free / total), free_ram_text(free * 1024)
            self.result = time.monotonic(), [(load, ""), ram]
            log_change("Server", "connected")

    def close(self):
        self.closing.set()
        if self.process:
            self.process.kill()
        self.thread.join(5)


# ---------------------------------------------------------------- Claude

def countdown(seconds):
    minutes = int(seconds // 60)
    hours, days = minutes // 60, minutes // (24 * 60)
    if days:
        return f"{days} d {hours % 24} h"
    if hours:
        return f"{hours} h {minutes % 60} min"
    return f"{minutes} min" if minutes else "now"


def age(seconds):
    return " ".join(countdown(max(0, seconds)).split()[:2])  # "2 h 14 min" -> "2 h"


def clock(timestamp):
    return time.strftime("%H:%M", time.localtime(timestamp))


def moment(timestamp):
    return f"{DAYS[time.localtime(timestamp).tm_wday]} {clock(timestamp)}"


class Claude:
    """The limits that statusline.py saved: one file for each Claude Code session."""

    def __init__(self, folder=SESSIONS):
        self.folder, self.changed, self.sessions = Path(folder), None, []

    def refresh(self):
        try:
            changed = self.folder.stat().st_mtime_ns  # each os.replace() in the folder changes it
        except OSError:
            changed = None
        if changed == self.changed:
            return
        # The time of a folder moves in steps, so one more change can leave a new time as it is. Then read again later.
        settled = time.time_ns() - (changed or 0) > 10 ** 9
        self.changed, self.sessions = changed if settled else 0, []
        for path in self.folder.glob("*.json"):
            try:
                data = json.loads(path.read_text("utf-8"))
                windows = {name: (float(data[name]["resets_at"]), percent(data[name]["used"]))
                           for name in ("five_hour", "seven_day") if name in data}
                self.sessions.append((float(data["ts"]), windows))
            except (OSError, ValueError, TypeError, KeyError, OverflowError):
                continue
        self.sessions.sort(key=lambda session: session[0], reverse=True)

    def window(self, name, now):
        """(reset time, percentage) from the newest session whose window is still open, or None."""
        return next((windows[name] for _, windows in self.sessions
                     if name in windows and windows[name][0] > now), None)

    def read(self, now):
        """The two rings. "~" starts the second line of a ring's text."""
        self.refresh()
        five, week = self.window("five_hour", now), self.window("seven_day", now)
        old = not self.sessions or now - self.sessions[0][0] > 30 * 60

        def limit(name, window, text):
            if not window:
                return name, -1, GREY, "~no data yet"
            return name, window[1], GREY if old else severity(window[1], CLAUDE), f"resets~{text(window[0])}"

        if five:
            return [limit("5-hour", five, lambda end: countdown(end - now)), limit("Weekly", week, moment)]
        # Some plans have a weekly limit only. Then the second ring shows how much of the week is gone.
        gone = "Week", -1, GREY, "~no data yet"
        if week:
            left = week[0] - now
            gone = "Week", percent(100 - 100 * left / (7 * DAY)), GREY, f"ends in~{countdown(left)}"
        return [limit("Claude", week, moment), gone]


def delete_old_sessions(folder, now):
    for path in Path(folder).glob("*"):
        try:
            if now - path.stat().st_mtime > 8 * DAY:
                path.unlink()
        except OSError:
            continue


# ---------------------------------------------------------------- Herdr and Paperclip

class Unavailable(Exception):
    """A message for the display. "~" starts the second line."""


def herdr_terminals():
    """All terminals of Herdr's core. This only reads. It does not start Herdr."""
    try:
        with open(HERDR, "r+b", buffering=0) as pipe:
            pipe.write(b'{"jsonrpc":"2.0","id":1,"method":"terminal.list","params":{}}\n')
            rest = b""
            while part := pipe.read(65536):
                *rows, rest = (rest + part).split(b"\n")
                for answer in map(json.loads, rows):
                    if answer.get("id") == 1:
                        return answer["result"]["terminals"]
    except FileNotFoundError:
        raise Unavailable("Herdr does not run.") from None
    except OSError:
        pass
    raise Unavailable("Herdr does not answer.")


def herdr_sessions():
    """[(state, time of that state, name)] of this computer's sessions. As in Herdr, "done" ends when you look at it."""
    sessions = []
    for terminal in herdr_terminals():
        status, labels = terminal.get("status") or {}, terminal.get("labels") or {}
        if "/" in terminal["address"] or terminal["state"] != "live":  # another computer's, or closed
            continue
        if status.get("state") == "done" and terminal.get("turn", 0) <= int(labels.get("herdr.seen", 0)):
            continue
        tab = labels.get("where", "").partition(" / ")[2]
        name = tab if tab and not tab.isdigit() else terminal.get("title") or terminal["address"]
        sessions.append((status.get("state"), (terminal.get("status_ms") or 0) / 1000, name))
    return sessions


def paperclip_get(settings, path):
    """One GET. http.client uses no proxy and follows no redirect, so the key goes to this address only."""
    url = urlsplit(settings["url"])
    connect = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    try:
        with contextlib.closing(connect(url.netloc, timeout=10)) as connection:
            connection.request("GET", path, headers={"Authorization": "Bearer " + settings["key"]})
            answer = connection.getresponse()
            if answer.status in (401, 403):
                raise Unavailable("Paperclip refuses the key.")
            if answer.status != 200:
                raise Unavailable(f"Paperclip: error {answer.status}.")
            return json.loads(answer.read())
    except (OSError, ValueError, http.client.HTTPException):
        raise Unavailable("Paperclip does not answer.") from None


def paperclip_tasks(settings=None):
    """[(state, time of the last change, title)] of all open tasks."""
    if not settings and not PAPERCLIP.exists():
        raise Unavailable("No key yet.~Run: python crabdash.py paperclip")
    settings = settings or json.loads(PAPERCLIP.read_text("utf-8"))
    path = f"/api/companies/{settings['company']}/issues?view=compact&limit=1000&status={','.join(TASK_STATES)}"
    return [(task["status"], datetime.fromisoformat(task["updatedAt"]).timestamp(), task["title"])
            for task in paperclip_get(settings, path)]


class List:
    """A page with rows. It reads in its own thread, so a slow answer never stops the display. It also reads while
    another page shows, for the red circle on its icon."""
    ROWS, FLIP = 5, 10  # rows on one screen, seconds until the next screen

    def __init__(self, page, name, count, nothing, states, read, every):
        self.page, self.name, self.count, self.nothing = page, name, count, nothing
        self.states, self.read, self.every = states, read, every
        self.thread, self.next_read, self.result = threading.Thread(), 0, (float("-inf"), [], "")

    def refresh(self):
        order, now = list(self.states), time.time()
        try:
            items = [item for item in self.read() if item[0] in self.states]
            items.sort(key=lambda item: (order.index(item[0]), -item[1]))
            rows = [(self.states[state][1], name, f"{self.states[state][0]}~{age(now - since)}")
                    for state, since, name in items]
            self.result = time.monotonic(), rows, "" if rows else self.nothing
            log_change(self.name, "ok")
        except Unavailable as reason:
            self.result = time.monotonic(), [], str(reason)
            log_change(self.name, str(reason).replace("~", " "))
        except Exception as error:
            log_once(error)
            self.result = time.monotonic(), [], "Error: see crabdash.log"

    def newest(self):
        """(rows, message). It reads again when it is time."""
        now = time.monotonic()
        if now >= self.next_read and not self.thread.is_alive():
            self.next_read = now + self.every
            self.thread = threading.Thread(target=self.refresh, daemon=True)
            self.thread.start()
            self.thread.join(0.3)  # mostly enough, so a tap shows new rows at once
        read_at, rows, message = self.result
        return (rows, message) if now - read_at <= 60 else ([], f"Waiting for {self.name}...")

    def line(self, shown):
        """`shown`: for how many seconds this page shows."""
        rows, message = self.newest()
        screens = max(1, -(-len(rows) // self.ROWS))
        screen = int(shown // self.FLIP) % screens
        title = f"{self.name}: {len(rows)} {self.count}" if rows else self.name
        corner = f"{screen + 1}/{screens}   " if screens > 1 else ""
        rows = rows[screen * self.ROWS:][:self.ROWS]
        return list_line(self.page, title, corner + clock(time.time()), message, rows)


def make_lists():
    return [List(1, "Herdr", "for you", "No session needs you.", SESSION_STATES, lambda: herdr_sessions(), every=2),
            List(2, "Paperclip", "open", "No open task.", TASK_STATES, lambda: paperclip_tasks(), every=30)]


def page_after(tap, page):
    x, y = tap
    return max(0, min(PAGES - 1, y * PAGES // 240)) if x < BAR else (page + 1) % PAGES


# ---------------------------------------------------------------- the lines

SIMPLE = str.maketrans("\u2013\u2014\u2018\u2019\u201c\u201d\u00b7\u2022\u2192\u00d7", "--''\"\"-->x")


def clean(text, size=23):
    """The display's fonts have only ASCII: "Preço" becomes "Preco"."""
    text = unicodedata.normalize("NFKD", text.translate(SIMPLE))
    return "".join(c for c in text if " " <= c <= "~" and c != "|").strip()[:size]


def list_line(page, title, corner, message, rows):
    fields = ["CL2", str(page), clean(title), clean(corner, 15), clean(message, 63)]
    for color, text, note in rows:
        fields += [str(color), clean(text, 79), clean(note)]
    return "|".join(fields + ["END"])


def badge_line(lists):
    """The red circle on each icon tells how many rows its list has. The dashboard has no circle."""
    counts = [0] + [len(page.newest()[0]) for page in lists]
    return "|".join(["CB2", *("99+" if count > 99 else str(count or "") for count in counts), "END"])


def line(now, meters):
    local = time.localtime(now)
    date = f"{DAYS[local.tm_wday]} {local.tm_mday} {MONTHS[local.tm_mon - 1]}"
    fields = ["CD2", clean(clock(now), 7), clean(date, 15)]
    for name, load, color, text in meters:
        fields += [clean(name, 7), str(load), str(color), clean(text)]
    return "|".join(fields + ["END"])


def current_line(claude, metrics, server):
    now = time.time()
    bars = [(name, load, severity(load, PC), text) for name, (load, text)
            in zip(("CPU", "RAM", "GPU", "Disk", "CPU", "RAM"), metrics.sample() + server.read())]
    return line(now, claude.read(now) + bars)


# ---------------------------------------------------------------- USB serial

def usb_ports():
    from serial.tools import list_ports
    return [port.device for port in list_ports.comports() if port.vid]  # Bluetooth ports have no vid


def open_port(device):
    import serial
    port = serial.Serial(baudrate=115200, timeout=0, write_timeout=2)
    port.dtr = port.rts = False  # before open(): these two lines reset the board
    port.port = device
    port.open()
    return port


class Link:
    """Finds the display and keeps the connection. poll() does one short step and sets `tap` to (x, y) after a tap.

    pyserial's errors are OSErrors, so this class needs no pyserial import.
    """

    def __init__(self, list_ports=usb_ports, open_port=open_port, clock=time.monotonic):
        self.list_ports, self.open_port, self.clock = list_ports, open_port, clock
        self.port, self.device, self.ready, self.tap, self.next_search = None, "", False, None, 0
        self.tried, self.rejected, self.said = {}, {}, set()

    def poll(self):
        """True when the display is connected."""
        now = self.clock()
        try:
            if self.port is None and now >= self.next_search:
                self.search(now)
            if self.ready:
                for row in self.rows():
                    if tap := re.fullmatch(r"TAP (-?\d+) (-?\d+)", row):
                        self.tap = int(tap[1]), int(tap[2])
            elif self.port:
                self.handshake(now)
        except OSError as error:
            self.lost(error)
        return self.ready

    def rows(self):
        """The complete rows that came since the last call."""
        *rows, rest = (self.text + self.port.read(4096).decode("ascii", errors="ignore")).split("\n")
        self.text = rest[-100:]
        return [row.strip() for row in rows]

    def send(self, text):
        try:
            self.port.write(text.encode("ascii") + b"\n")
        except OSError as error:
            self.lost(error)

    def search(self, now):
        self.next_search = now + 3
        devices = self.list_ports()
        self.rejected = {device: until for device, until in self.rejected.items() if device in devices}
        # The port with the oldest try comes first, so one bad port cannot block the others.
        for device in sorted(devices, key=lambda device: self.tried.get(device, 0)):
            if now < self.rejected.get(device, 0):
                continue
            self.tried[device] = now
            try:
                self.port = self.open_port(device)
            except OSError as error:
                self.say_once(f"{device} does not open", error)
                continue
            self.device, self.opened, self.next_question, self.text = device, now, now, ""
            return

    def handshake(self, now):
        if "CRABDASH 2" in self.rows():
            self.ready = True
            self.said.clear()
            log.info("connected: %s", self.device)
        elif now - self.opened >= 5:
            self.say_once(f"{self.device} is not a CrabDash display with the firmware of this version")
            self.rejected[self.device] = now + 30
            self.close()
        elif now >= self.next_question:
            self.next_question = now + 1
            self.port.write(b"?\n")

    def lost(self, error):
        if self.ready:
            log.info("lost: %s (%s)", self.device, error)
        else:
            self.say_once(f"{self.device or 'the port list'} failed", error)
        self.next_search = self.clock() + 3
        self.close()

    def close(self):
        port, self.port, self.ready = self.port, None, False
        try:
            if port:
                port.close()
        except OSError:
            pass  # the cable is out

    def say_once(self, message, error=""):
        if message not in self.said:
            self.said.add(message)
            log.info("%s %s", message, error)


# ---------------------------------------------------------------- commands

known_errors, states = set(), {}


def log_change(name, state):
    """So the log tells since when a source works, or why it does not."""
    if states.get(name) != state:
        states[name] = state
        log.info("%s: %s", name, state)


def log_once(error):
    """The display must continue, so an error goes to the log. Each kind of error once a day."""
    kind = (type(error), traceback.extract_tb(error.__traceback__)[-1].lineno)
    if kind not in known_errors:
        known_errors.add(kind)
        log.error("unexpected error", exc_info=error)


def is_running():
    handle = kernel32.OpenMutexW(0x00100000, False, MUTEX)  # SYNCHRONIZE
    if handle:
        kernel32.CloseHandle(handle)
    return bool(handle)


def run():
    stop_event = kernel32.CreateEventW(None, True, False, STOP_EVENT)
    mutex = kernel32.CreateMutexW(None, False, MUTEX)  # Windows frees both when this process ends
    if ctypes.get_last_error() == 183 or not (mutex and stop_event):  # ERROR_ALREADY_EXISTS
        return print("CrabDash runs already.")
    DATA.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(DATA / "crabdash.log", maxBytes=200_000, backupCount=1,
                                                   encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)

    claude, metrics, server, link, lists = Claude(), Metrics(), Server(), Link(), make_lists()
    page, since, dashboard, next_line, next_cleanup = 0, 0, "", 0, 0  # page 0 is the dashboard
    while kernel32.WaitForSingleObject(stop_event, 50) != 0:  # 0: `stop` set the event. 50 ms: a tap must feel quick
        now = time.monotonic()
        try:
            if now >= next_cleanup:
                next_cleanup = now + DAY
                known_errors.clear()
                delete_old_sessions(SESSIONS, time.time())
            ready = link.poll()
            tap, link.tap = link.tap, None
            if tap:
                page, since = page_after(tap, page), now
                log.info("tap at %d,%d: page %d", *tap, page + 1)
            if not ready or now < next_line and not tap:
                continue
            if now >= next_line:  # also while a list shows, because the load is the mean since the last call
                next_line = now + 1
                dashboard = current_line(claude, metrics, server)
            shown = lists[page - 1].line(now - since) if page else dashboard
            link.send(badge_line(lists) + "\n" + shown)
        except Exception as error:
            log_once(error)
    link.close()
    server.close()


def once():
    metrics, server = Metrics(), Server()
    time.sleep(1)
    if ssh_command():
        wait_until(lambda: server.read()[0][0] >= 0)
    print(current_line(Claude(), metrics, server))
    server.close()
    lists = make_lists()
    for page in lists:
        page.line(0)
        page.thread.join(15)
        print(page.line(0))
    print(badge_line(lists))


def stop():
    event = kernel32.OpenEventW(0x0002, False, STOP_EVENT)  # EVENT_MODIFY_STATE
    if not event:
        return print("CrabDash does not run.")
    kernel32.SetEvent(event)
    kernel32.CloseHandle(event)
    print("CrabDash stopped." if wait_until(lambda: not is_running()) else "CrabDash did NOT stop in 10 s.")


def wait_until(condition, seconds=10):
    end = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > end:
            return False
        time.sleep(0.1)
    return True


def status_command(python=None, script=HERE / "statusline.py"):
    # Claude Code runs it through Git Bash, which removes backslashes.
    paths = [str(path).replace("\\", "/") for path in (python or sys._base_executable, script)]
    python, script = [path if re.fullmatch(r"[\w:/.-]+", path) else f'"{path}"' for path in paths]
    return f"{python} -I -S {script}"


def set_status_line(path, add):
    """Adds or removes CrabDash's statusLine in settings.json. Another statusLine stays as it is."""
    try:
        settings = json.loads(path.read_text("utf-8-sig")) if path.exists() else {}
        old = settings.get("statusLine")
    except (ValueError, AttributeError):
        return print(f"Status line: {path} is not valid JSON. Nothing changed.")
    ours = isinstance(old, dict) and "crabdash/pc/statusline.py" in str(old.get("command"))
    new = {"type": "command", "command": status_command()}
    if add and old == new:
        return print("Status line: installed already.")
    if add and "statusLine" in settings and not ours:
        return print("Status line: settings.json has another statusLine. Nothing changed. To use CrabDash's, remove "
                     f"that key and install again, or give the same stdin to this in your script: {new['command']}")
    if not add and not ours:
        return print("Status line: CrabDash's is not in settings.json. Nothing changed.")
    if add:
        settings["statusLine"] = new
    else:
        del settings["statusLine"]
    path.parent.mkdir(parents=True, exist_ok=True)
    backup, temp = (path.with_name(path.name + end) for end in (".before-crabdash", ".crabdash-tmp"))
    if path.exists() and not backup.exists():
        shutil.copy2(path, backup)
    temp.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n", "utf-8", newline="\n")
    os.replace(temp, path)
    print("Status line:", "added to" if add else "removed from", "settings.json.")


def paperclip():
    """Asks for Paperclip's address and an API key, checks both, then saves them in PAPERCLIP."""
    local = "http://127.0.0.1:3100"
    settings = {"url": input(f"Paperclip's address (Enter = {local}): ").strip() or local,
                "key": getpass.getpass("API key (it stays hidden): ").strip()}
    try:
        settings["company"] = paperclip_get(settings, "/api/agents/me")["companyId"]
        tasks = paperclip_tasks(settings)
    except Unavailable as reason:
        sys.exit(f"{reason} Nothing saved.")
    DATA.mkdir(parents=True, exist_ok=True)
    PAPERCLIP.write_text(json.dumps(settings), "utf-8")
    print(f"Saved. Open tasks: {len(tasks)}.")


def install():
    if not PYTHONW.exists():
        sys.exit("First make the venv in this folder: python -m venv .venv, then "
                 r".venv\Scripts\python -m pip install -r requirements.txt")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        winreg.SetValueEx(key, "CrabDash", 0, winreg.REG_SZ, f'"{PYTHONW}" "{HERE / "crabdash.py"}"')
    print("Autostart: on.")
    set_status_line(SETTINGS, add=True)
    start()


def launch(command):
    """Starts a hidden program that stays when its starter closes. The shell of an agent can hold its programs in a job
    object, and Windows ends the whole job when the agent closes. So the program leaves the job."""
    hidden = subprocess.CREATE_NO_WINDOW
    try:
        return subprocess.Popen(command, cwd=HERE, creationflags=hidden | subprocess.CREATE_BREAKAWAY_FROM_JOB)
    except PermissionError:  # this job lets no program leave
        program = subprocess.Popen(command, cwd=HERE, creationflags=hidden)
        print("Program: it ends together with this terminal.", flush=True)
        return program


def start():
    if is_running():
        return print("Program: runs already.")
    launch([PYTHONW, HERE / "crabdash.py"])
    print("Program: started." if wait_until(is_running) else "Program: did NOT start.")


def uninstall():
    stop()
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        try:
            ours = "crabdash.py" in winreg.QueryValueEx(key, "CrabDash")[0]
        except FileNotFoundError:
            ours = False
        if ours:
            winreg.DeleteValue(key, "CrabDash")
    print("Autostart: off." if ours else "Autostart: CrabDash's value is not there. Nothing changed.")
    set_status_line(SETTINGS, add=False)


if __name__ == "__main__":
    commands = {"run": run, "once": once, "start": start, "stop": stop, "install": install, "uninstall": uninstall,
                "paperclip": paperclip}
    command = commands.get(sys.argv[1] if len(sys.argv) > 1 else "run")
    if len(sys.argv) > 2 or not command:
        sys.exit(__doc__)
    try:
        command()
    except KeyboardInterrupt:
        pass
