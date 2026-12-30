# CrabDash: how it works

A small desk display for a Windows laptop. It runs on the "Cheap Yellow Display" (ESP32-2432S028R, 2.8", 320×240),
over the USB cable. It needs no Wi-Fi and no password. It has three pages. The bar on the left has an icon for each one,
and a tap on an icon opens its page. A tap on another place shows the next page. A red circle on the icon of a list
tells how many rows the list has.

1. Claude's usage limits (5-hour and weekly), the PC's load (CPU, RAM, GPU, disk), and the load of a
   [server](#where-the-server-numbers-come-from) (CPU, RAM).
2. [Herdr](#where-the-herdr-list-comes-from): this computer's Claude Code sessions that need an answer or are done.
3. [Paperclip](#where-the-paperclip-list-comes-from): all open tasks.

## Why a new, small firmware in a ClawPal fork

| Way | Trade-off | Decision |
|---|---|---|
| Port ClawPal's whole firmware | It needs an ESP32-S3 with PSRAM. This board has 520 KB of RAM, no PSRAM and 4 MB of flash. | No |
| Small firmware with ClawPal's colours | Two layouts (dashboard and list), no Wi-Fi, no settings page. | **Yes** |
| Draw everything on the PC and stream pictures | About 150 KB for each picture is too slow over USB serial. | No |

Everything new is in `crabdash/`. The rest of this repository is ClawPal, unchanged, so that its updates still merge.
The icons are from Font Awesome Free 5 (CC BY 4.0), which is in this repository as a part of LVGL.

## Parts

```
crabdash/firmware/   PlatformIO project (Arduino, LovyanGFX, LVGL 8.4)
  src/dash.h         the two models and the functions that both the display and the simulator use
  src/dash_ui.c      reads one line, draws the dashboard, a list or the red circles
  src/main.cpp       display, touch, USB serial
  src/icons.h        the icons. icons.py makes this file
crabdash/sim/        the same screen on the PC: checks the layout, saves PNG files (zig cc)
crabdash/pc/         the PC program (Python)
  crabdash.py        reads the PC, the server, Claude, Herdr and Paperclip, sends one page each second
  statusline.py      Claude Code's status line: saves the limits that Claude Code gives it
```

The display is simple on purpose. The PC program makes each name, text and colour, and it selects the page after a tap.
So a change of these needs no new firmware. One more list needs one more icon.

## The lines (PC to display)

115200 baud, 8N1, ASCII, one page each second, `|` between the fields, `\n` at the end, 700 bytes or fewer. The display
shows the page of the line that it gets. The dashboard:

```
CD2|15:42|Sun 27 Dec|Claude|18|1|resets~Fri 21:00|Week|26|0|ends in~5 d 5 h|CPU|48|2|3.9 GHz|RAM|82|2|2.8 GB free|GPU|12|2|3D|Disk|3|2|37 GB free|CPU|7|2||RAM|31|2|11 GB free|END
```

| Field | Content |
|---|---|
| 0 | `CD2` |
| 1 | clock, `HH:MM` |
| 2 | date, `Sun 27 Dec` |
| 3 to 34 | eight meters with four fields each: name (7 bytes or fewer), percentage (`0` to `100`, `-1` = no data), colour, text (23 bytes or fewer). First the two rings, then four rows for the PC, then two rows for the server |
| 35 | `END` |

Colours: `0` grey, `1` Claude's orange, `2` blue, `3` amber, `4` red. In the text of a ring, `~` starts the second line.

A list:

```
CL2|1|Herdr: 2 for you|15:42||3|LOGIN PAGE|answer~2 min|2|Weekly report|done~14 min|END
```

| Field | Content |
|---|---|
| 0 | `CL2` |
| 1 | the icon that is bright: `1` Herdr, `2` Paperclip |
| 2 | title (23 bytes or fewer) |
| 3 | the right corner: the clock, and `1/3` before it when the list has more screens (15 bytes or fewer) |
| 4 | message in the middle when there are no rows, `~` starts the second line (63 bytes or fewer) |
| 5 to 19 | up to five rows with three fields each: colour, text (79 bytes or fewer), note with two lines (23 bytes or fewer) |
| last | `END` |

The red circles on the icons come in a line of their own, before the line of each page:

```
CB2||3|12|END
```

It has one text for each icon, from top to bottom: the number of rows of its list (`99+` for more than 99). An empty
text is no circle. A firmware that does not know this line ignores it.

The display ignores a line with another start, another end or a wrong number of fields.

## The answers (display to PC)

- `CRABDASH 2\n` when the display starts, and each time it reads `?\n`. The PC program sends data only to a port that
  gave this answer. The number is the version of the lines, so a program and a firmware of two versions do not mix.
- `TAP 20 120\n` after a short touch: the place on the screen, from the left (0 to 319) and from the top (0 to 239). At
  the edge it can be some dots outside. The PC program sends the new page at once.

## What the display does by itself

- No good line for 10 s: "Waiting for PC", no icon is bright or has a red circle, and the light goes to its lowest
  level.
- No good line for 5 min: the light goes off. The next good line turns it on.
- A touch of 1.5 s changes the brightness (100 %, 50 %, 15 %). A touch of 6 s turns the picture upside down. The
  display remembers both.

## The two lists

A list with more than five rows shows the next five each 10 s. The red circle on its icon has the number of its rows, on
each page. So the PC program always reads both lists: Herdr each 2 s, Paperclip each 30 s, in second threads, so a slow
answer does not stop the display. No row, no answer or no key: no circle.

### Where the Herdr list comes from

Herdr's core answers `terminal.list` on its named pipe. The program only reads, and it does not start Herdr. The list has
the sessions of this computer that Herdr marks: first the ones that wait for an answer or stopped with an error, then the
ones that are done. As in Herdr, "done" goes away when you look at the session. The name is the name of the tab. A tab
with only a number shows the title of its session.

### Where the Paperclip list comes from

Paperclip's API gives the tasks with the status `blocked`, `in_review`, `in_progress`, `todo` and `backlog`, in this
order, each time the last changed task first. It needs an API key. Make one on Paperclip's page of an agent ("API Keys"),
then run `python crabdash.py paperclip` and paste it. The key goes to `%LOCALAPPDATA%\crabdash\paperclip.json`, and from
there only to the address that you gave. Paperclip has no key that can only read, but the program sends only two GET
requests: `/api/agents/me` and the list of the tasks. Delete the file to remove the key from this computer.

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

## Where the server numbers come from

The program opens one SSH connection to the host `crabdash-server` and keeps it open. There, a small loop in the shell
sends one row each 2 s: the CPU counters from `/proc/stat`, and `MemTotal` and `MemAvailable` from `/proc/meminfo`. The
server needs Linux and an SSH login, and no new program. CPU is the busy time between two rows. RAM is the memory that
programs cannot get (total minus available).

Add the host to `~/.ssh/config`. The program finds it in 30 s or less, also when it runs already:

```
Host crabdash-server
  HostName 192.0.2.10
  User me
  IdentityFile ~/.ssh/crabdash_ed25519
  IdentitiesOnly yes
```

Log in once by hand (`ssh crabdash-server`), so that SSH knows the server. The key must have no passphrase, or it must
be in the SSH agent, because the program cannot type. The best way is a new key that can do nothing else. Put it in one
row of `~/.ssh/authorized_keys` on the server, with the command in front of it:

```
restrict,command="while read -r cpu < /proc/stat && echo $cpu $(grep -E '^Mem(Total|Available)' /proc/meminfo); do sleep 2; done" ssh-ed25519 AAAA... crabdash
```

The display says "not set up" when the host is not in the file, and "no answer" when no row came for 10 s. After a lost
connection, the program tries again each 30 s.
