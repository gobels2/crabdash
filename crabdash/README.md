# CrabDash: how it works

A small desk display for a Windows laptop. One screen shows Claude's usage limits (5-hour and weekly) and the
PC's load (CPU, RAM, GPU, disk). It runs on the "Cheap Yellow Display" (ESP32-2432S028R, 2.8", 320×240), over the
USB cable. It needs no Wi-Fi and no password.

## Why a new, small firmware in a ClawPal fork

| Way | Trade-off | Decision |
|---|---|---|
| Port ClawPal's whole firmware | It needs an ESP32-S3 with PSRAM. This board has 520 KB of RAM, no PSRAM and 4 MB of flash. | No |
| Small firmware with ClawPal's colours and crab | One screen, no Wi-Fi, no settings page. | **Yes** |
| Draw everything on the PC and stream pictures | About 150 KB for each picture is too slow over USB serial. | No |

Everything new is in `crabdash/`. The rest of this repository is ClawPal, unchanged, so that its updates still merge.
The crab is ClawPal's file `firmware/main/assets/buddy_mascot.c`.

## Parts

```
crabdash/firmware/   PlatformIO project (Arduino, LovyanGFX, LVGL 8.4)
  src/dash.h         the model and the three functions that both the display and the simulator use
  src/dash_ui.c      reads one line, draws the screen
  src/main.cpp       display, touch, USB serial
crabdash/sim/        the same screen on the PC: checks the layout, saves PNG files (zig cc)
crabdash/pc/         the PC program (Python)
  crabdash.py        reads the PC and Claude, sends one line each second
  statusline.py      Claude Code's status line: saves the limits that Claude Code gives it
```

The display is simple on purpose: the PC program makes every text, so a new text needs no new firmware.

## The line (PC to display)

115200 baud, 8N1, ASCII, one line each second, `|` between the fields, `\n` at the end, 200 bytes or fewer:

```
CD1|15:42|Sun 27 Dec|1|36|2 h 14 min|51|Thu 09:00|48|3.9 GHz|82|2.8 GB free|12|3D|3|37 GB free|END
```

| Field | Content |
|---|---|
| 0 | `CD1` |
| 1 | clock, `HH:MM` |
| 2 | date, `Sun 27 Dec` |
| 3 | mood: `0` idle, `1` Claude answered in the last 90 s, `2` a Claude window is at 90 % or more, `3` no Claude data from the last 30 min |
| 4 to 15 | six meters, each one a percentage (`0` to `100`, `-1` = no data) and a text of 23 bytes or fewer. Order: Claude 5-hour, Claude weekly, CPU, RAM, GPU, disk |
| 16 | `END` |

The display ignores a line with another start, another end or fewer fields. Mood 3 comes before mood 2, and mood 2
before mood 1.

## The answer (display to PC)

The display sends `CRABDASH 1\n` when it starts, and each time it reads `?\n`. The PC program sends data only to a
port that gave this answer.

## What the display does by itself

- No good line for 10 s: "Waiting for the PC", the crab sleeps, and the light goes to its lowest level.
- No good line for 5 min: the light goes off. The next good line turns it on.
- A tap changes the brightness (100 %, 50 %, 15 %). A touch of 1.5 s turns the picture upside down. The display
  remembers both.
- A meter is amber from 85 % and red from 95 %.

## Where the Claude numbers come from

Claude Code gives its status line command a JSON text with `rate_limits.five_hour` and `rate_limits.seven_day`
(`used_percentage`, `resets_at`). `statusline.py` saves them. CrabDash reads no login, no token and no transcript.
Claude Code sends the limits only for Pro, Max and Ultra plans, after the first answer of a session.

An old session can run its status line again with old numbers. So each session has its own file, and
`statusline.py` writes it only when that session had a new answer. The PC program uses, for each window, the newest
file whose `resets_at` is still in the future. No such file: `-1`, because usage from another computer is unknown.

## Where the PC numbers come from

The same sources as Task Manager: CPU is busy time (`GetSystemTimes`), RAM is `GlobalMemoryStatusEx`, GPU is the
busiest engine (`\GPU Engine(*)\Utilization Percentage`), disk is active time
(100 minus `\PhysicalDisk(_Total)\% Idle Time`) with the free space of `C:`.
