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

The display is simple on purpose. The PC program makes each name, text and colour, so a change of these needs no new
firmware.

## The line (PC to display)

115200 baud, 8N1, ASCII, one line each second, `|` between the fields, `\n` at the end, 255 bytes or fewer:

```
CD1|15:42|Sun 27 Dec|1|Claude|18|1|resets~Fri 21:00|Week|26|0|ends in~5 d 5 h|CPU|48|2|3.9 GHz|RAM|82|2|2.8 GB free|GPU|12|2|3D|Disk|3|2|37 GB free|END
```

| Field | Content |
|---|---|
| 0 | `CD1` |
| 1 | clock, `HH:MM` |
| 2 | date, `Sun 27 Dec` |
| 3 | mood: `0` idle, `1` Claude answered in the last 90 s, `2` a Claude window is at 90 % or more, `3` no Claude data from the last 30 min |
| 4 to 27 | six meters with four fields each: name (7 bytes or fewer), percentage (`0` to `100`, `-1` = no data), colour, text (23 bytes or fewer). First the two rings, then the four bars |
| 28 | `END` |

Colours: `0` grey, `1` Claude's orange, `2` blue, `3` amber, `4` red. In the text of a ring, `~` starts the second line.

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

## The two rings

- A plan with a weekly limit only: the first ring is Claude's use of this week, the second ring (grey) is how much of
  the week is gone. The first number is higher than the second one: you use Claude faster than the week goes.
- A plan with both limits: the first ring is the 5-hour limit, the second one is the weekly limit.
- A meter is amber from 85 % and red from 95 %. A Claude ring is grey when its number is older than 30 min.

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
