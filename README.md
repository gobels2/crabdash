# CrabDash

A small desk display for a Windows laptop. One look shows how much of your Claude limit is used, how much of the week is
gone, and how busy the PC is: CPU, RAM, GPU and disk. It can also show the CPU and the RAM of a Linux server. The icons
on the left open two more pages: the Claude Code sessions in Herdr that need you, and the open tasks in Paperclip. A red
circle on an icon tells how many there are.

<img src="crabdash/screen.png" width="480" alt="The CrabDash screen: a bar with three icons, two of them with a number in a red circle, two rings with Claude's weekly usage and the part of the week that is gone, the clock, four rows for the PC (CPU, RAM, GPU, disk) and two rows for the server (CPU, RAM).">

<img src="crabdash/lists.png" width="640" alt="The two list pages. Herdr: one session needs an answer, one stopped with an error, one is done. Paperclip: the first five of twelve open tasks, each with its status and its age.">

- **Hardware:** the "Cheap Yellow Display" (ESP32-2432S028R, 2.8", 320×240), about 10 to 15 dollars. One USB data cable.
- **No Wi-Fi, and no login token of Claude.** The PC sends two lines of text each second over USB. The Claude numbers
  come from Claude Code's own status line.
- **The colours tell you more:** a meter is amber from 85 % and red from 95 %. A Claude ring is grey when there is no
  news from Claude for 30 minutes.
- **It fits your plan:** with a 5-hour limit, the rings show the 5-hour and the weekly limit.
- **The server and the two lists are optional:** without them, their places say so, and the rest works as before.

CrabDash is a fork. It is **based on [ClawPal](https://github.com/Kaayoos/clawpal) by
[MinimalPulse](https://minimalpulse.com/)** and is independently maintained by [gobels2](https://github.com/gobels2).
ClawPal is the full product: more boards (ESP32-S3), Wi-Fi, many apps and a real installer. Its README is in
[README-CLAWPAL.md](README-CLAWPAL.md).

## Install

You need Windows, [Python 3.12](https://www.python.org/) or newer, [PlatformIO](https://platformio.org/) and Claude Code
with a Pro, Max or Ultra plan.

1. Connect the board with a USB **data** cable. Many of these boards do not work with a USB-C to USB-C cable: use a USB-A
   port. Windows must show a new COM port (driver: CH340). If the screen lights but no port appears, the cable carries
   only power.
2. Flash the board (replace COM5 with your port):

   ```powershell
   cd crabdash\firmware
   pio run -t upload --upload-port COM5
   ```

3. Install the PC program:

   ```powershell
   cd crabdash\pc
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   python crabdash.py install
   ```

`install` starts the program, adds it to the Windows autostart, and adds a `statusLine` to `~/.claude/settings.json`
(only when there is none, with a backup in `settings.json.before-crabdash`). The Claude numbers appear after the next
answer in Claude Code.

4. Only for the Paperclip page: make an API key on Paperclip's page of an agent ("API Keys"), then run
   `python crabdash.py paperclip` and paste the key. The Herdr page needs no step.
5. Only for the server's CPU and RAM: add a host with the name `crabdash-server` to `~/.ssh/config`. The steps are in
   [crabdash/README.md](crabdash/README.md#where-the-server-numbers-come-from).

## Use

| Action | Result |
|---|---|
| Tap an icon | Opens its page: the dashboard, Herdr or Paperclip |
| Tap another place | The next page |
| Hold the screen for 1.5 s | Brightness: 100 %, 50 %, 15 % |
| Hold the screen for 6 s | Turns the picture upside down, for the other way to put the board on the desk |
| `python crabdash.py once` | Prints the line of each page |
| `python crabdash.py paperclip` | Asks for Paperclip's address and key, checks them and saves them |
| `python crabdash.py stop` | Stops the program and frees the COM port. Do this before you flash the board |
| `python crabdash.py start` | Starts it again, with no window. It stays when you close the terminal |
| `python crabdash.py uninstall` | Removes the autostart and the status line |

The log is `%LOCALAPPDATA%\crabdash\crabdash.log`.

## Change it

[crabdash/README.md](crabdash/README.md) has the parts, the line formats and the reasons.
`python crabdash/sim/sim.py` draws the screen on the PC with the same code as the board, so you can change the picture
without the hardware. `python -m unittest` in `crabdash/pc` tests the PC program.

## Licence

GPL-3.0, like ClawPal. See [LICENSE](LICENSE), [NOTICE](NOTICE), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and
[TRADEMARKS.md](TRADEMARKS.md). Changes to ClawPal since 27 December 2026: the folder `crabdash/`, this README, and the
new name of ClawPal's README. All other files are ClawPal's.

Not affiliated with or endorsed by MinimalPulse or Anthropic. Claude is a trademark of Anthropic.
