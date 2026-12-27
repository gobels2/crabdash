"""CrabDash, PC side: sends Claude's usage limits and the PC's load to the USB display, one line each second.

python crabdash.py [run | once | start | stop | install | uninstall]      The line format is in ../README.md
"""
import ctypes
import json
import logging
import logging.handlers
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
import winreg
from ctypes import wintypes
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ["LOCALAPPDATA"]) / "crabdash"
SESSIONS = DATA / "sessions"
SETTINGS = (Path.home() / ".claude" / "settings.json").resolve()
PYTHONW = HERE / ".venv" / "Scripts" / "pythonw.exe"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
MUTEX, STOP_EVENT = r"Local\CrabDash", r"Local\CrabDashStop"
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
GIB = 1024 ** 3
NO_DATA = (-1, "")
GREY, CLAUDE, PC, WARNING, CRITICAL = range(5)  # the display's colours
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
        return status.load, f"{status.free / GIB:.1f} GB free"

    def gpu(self):
        return busiest_engine(self.counters.values(self.GPU))

    def disk(self):
        load = percent(100 - self.counters.value(self.IDLE))
        return load, free_disk_text(shutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\").free)


# ---------------------------------------------------------------- Claude

def countdown(seconds):
    minutes = int(seconds // 60)
    hours, days = minutes // 60, minutes // (24 * 60)
    if days:
        return f"{days} d {hours % 24} h"
    if hours:
        return f"{hours} h {minutes % 60} min"
    return f"{minutes} min" if minutes else "now"


def moment(timestamp):
    local = time.localtime(timestamp)
    return f"{DAYS[local.tm_wday]} {local.tm_hour:02}:{local.tm_min:02}"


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
        self.changed, self.sessions = changed, []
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
        """(mood, [the two rings]). "~" starts the second line of a ring's text."""
        self.refresh()
        five, week = self.window("five_hour", now), self.window("seven_day", now)
        age = now - self.sessions[0][0] if self.sessions else float("inf")
        old = age > 30 * 60

        def limit(name, window, text):
            if not window:
                return name, -1, GREY, "~no data yet"
            return name, window[1], GREY if old else severity(window[1], CLAUDE), f"resets~{text(window[0])}"

        if five:
            rings = [limit("5-hour", five, lambda end: countdown(end - now)), limit("Weekly", week, moment)]
        else:  # some plans have a weekly limit only: then the second ring shows how much of the week is gone
            rings = [limit("Claude", week, moment), ("Week", -1, GREY, "~no data yet")]
            if week:
                left = week[0] - now
                rings[1] = "Week", percent(100 - 100 * left / (7 * DAY)), GREY, f"ends in~{countdown(left)}"
        if old:
            mood = 3
        elif max((window[1] for window in (five, week) if window), default=0) >= 90:
            mood = 2
        else:
            mood = 1 if age <= 90 else 0
        return mood, rings


def delete_old_sessions(folder, now):
    for path in Path(folder).glob("*"):
        try:
            if now - path.stat().st_mtime > 8 * DAY:
                path.unlink()
        except OSError:
            continue


# ---------------------------------------------------------------- the line

def clean(text, size=23):
    return "".join(c for c in text if " " <= c <= "~" and c != "|")[:size]


def line(now, mood, meters):
    local = time.localtime(now)
    date = f"{DAYS[local.tm_wday]} {local.tm_mday} {MONTHS[local.tm_mon - 1]}"
    fields = ["CD1", clean(f"{local.tm_hour:02}:{local.tm_min:02}", 7), clean(date, 15), str(mood)]
    for name, load, color, text in meters:
        fields += [clean(name, 7), str(load), str(color), clean(text)]
    return "|".join(fields + ["END"])


def current_line(claude, metrics):
    now = time.time()
    mood, rings = claude.read(now)
    bars = [(name, load, severity(load, PC), text)
            for name, (load, text) in zip(("CPU", "RAM", "GPU", "Disk"), metrics.sample())]
    return line(now, mood, rings + bars)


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
    """Finds the display and keeps the connection. poll() does one short step each second.

    pyserial's errors are OSErrors, so this class needs no pyserial import.
    """

    def __init__(self, list_ports=usb_ports, open_port=open_port, clock=time.monotonic):
        self.list_ports, self.open_port, self.clock = list_ports, open_port, clock
        self.port, self.device, self.ready, self.next_search = None, "", False, 0
        self.tried, self.rejected, self.said = {}, {}, set()

    def poll(self):
        """True when the display is connected."""
        now = self.clock()
        try:
            if self.port is None and now >= self.next_search:
                self.search(now)
            if self.ready:
                self.port.read(4096)  # keep the input buffer empty
            elif self.port:
                self.handshake(now)
        except OSError as error:
            self.lost(error)
        return self.ready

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
            self.device, self.opened, self.text = device, now, ""
            return

    def handshake(self, now):
        self.text += self.port.read(4096).decode("ascii", errors="ignore")
        if any(row.startswith("CRABDASH") for row in self.text.splitlines()):
            self.ready = True
            self.said.clear()
            log.info("connected: %s", self.device)
        elif now - self.opened >= 5:
            self.say_once(f"{self.device} is not a CrabDash display")
            self.rejected[self.device] = now + 30
            self.close()
        else:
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

    claude, metrics, link = Claude(), Metrics(), Link()
    next_cleanup, known_errors, wait = 0, set(), 0
    while kernel32.WaitForSingleObject(stop_event, wait) != 0:  # 0: `stop` set the event
        start = time.monotonic()
        try:
            if start >= next_cleanup:
                next_cleanup = start + DAY
                known_errors.clear()
                delete_old_sessions(SESSIONS, time.time())
            if link.poll():
                link.send(current_line(claude, metrics))
        except Exception as error:  # the display must continue; log each kind of error once a day
            kind = (type(error), traceback.extract_tb(error.__traceback__)[-1].lineno)
            if kind not in known_errors:
                known_errors.add(kind)
                log.exception("unexpected error")
        wait = max(100, int(1000 - 1000 * (time.monotonic() - start)))
    link.close()


def once():
    metrics = Metrics()
    time.sleep(1)
    print(current_line(Claude(), metrics))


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


def install():
    if not PYTHONW.exists():
        sys.exit("First make the venv in this folder: python -m venv .venv, then "
                 r".venv\Scripts\python -m pip install -r requirements.txt")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        winreg.SetValueEx(key, "CrabDash", 0, winreg.REG_SZ, f'"{PYTHONW}" "{HERE / "crabdash.py"}"')
    print("Autostart: on.")
    set_status_line(SETTINGS, add=True)
    start()


def start():
    if is_running():
        return print("Program: runs already.")
    subprocess.Popen([PYTHONW, HERE / "crabdash.py"], cwd=HERE, creationflags=subprocess.CREATE_NO_WINDOW)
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
    commands = {"run": run, "once": once, "start": start, "stop": stop, "install": install, "uninstall": uninstall}
    command = commands.get(sys.argv[1] if len(sys.argv) > 1 else "run")
    if len(sys.argv) > 2 or not command:
        sys.exit(__doc__)
    try:
        command()
    except KeyboardInterrupt:
        pass
