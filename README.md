# Nova Kine status light

Turns the connection LED on a Luminkey Nova Kine keyboard into a status light. It blinks in a colour you choose when something needs you: a finished download, a failed backup, a website that's down, Claude Code waiting for an answer, or anything else you can check with a script.

You set it up in one config file, and you can add your own kinds of checks with a few lines of Python.

## What you need

- A Nova Kine connected by USB. This has been tested on one keyboard (USB ID `36B0:3124`).
- Windows 10 or 11
- [Python](https://www.python.org/downloads/) 3.10 or newer

## Install

Download this project, open PowerShell in its folder and run:

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1
```

This starts the light, adds a tray icon, and makes it start when you log in. Run the same command again to update. Everything is installed in `.nova-kine-light` in your user folder.

To check that it works, create the example trigger's file. The LED should blink orange:

```powershell
New-Item "$HOME\.nova-kine-light\triggers\example"
```

Delete the file to stop it:

```powershell
Remove-Item "$HOME\.nova-kine-light\triggers\example"
```

To uninstall:

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1 -Uninstall
```

## Set up your triggers

Right-click the tray icon and choose **Edit config**. Changes apply when you save. If there's a mistake, a notification tells you what it is and the old config stays in use.

```json
{
  "always_on": { "color": "#404040", "enabled": false },
  "triggers": [
    { "name": "backup-failed", "source": "file", "color": "#FF0000", "severity": 3 },
    { "name": "site-down", "source": "url", "url": "https://example.com", "on_when": "failure", "color": "#FF00B4" }
  ]
}
```

`always_on` is a steady light for when no trigger is active. Active triggers take turns, one second each, in the order you list them. Set `"blink_ms"` next to `always_on` to change that (default 1000).

| Trigger setting | What it does |
|---|---|
| `name` | Your label for it. Each one must be different |
| `source` | What to check. See the next table |
| `color` | RGB hex. Darker colours are dimmer |
| `severity` | How fast it blinks, 1 (default) to 5. One blink takes 1000 ms divided by this |
| `severity_waiting` | The same, for sources that can report "waiting". Default 2 |
| `every` | Seconds between checks |
| `on_when` | `success` (default) or `failure`, to light up when the check fails instead |
| `enabled` | `false` switches the trigger off without deleting it |
| `menu` | `false` keeps the trigger out of the tray menu. Useful for ones that change all the time |
| `link` | What to open when you click it in the tray menu: a web address, file or folder |

| Source | The light is on while | Settings |
|---|---|---|
| `file` | A file exists | `path` (default: `.nova-kine-light\triggers\<name>`), `max_age` (ignore the file if it wasn't written in this many seconds) |
| `command` | A Windows command succeeds | `command` |
| `url` | A web address loads | `url` |
| `transmission` | A finished torrent is still listed in Transmission | `urls`: a list, tried in order |
| `home-assistant` | A Home Assistant entity is in a given state | `entity` (or a list of them), then `is` (default `on`), `is_not`, `above` or `below`. Needs a token, see below |
| `claude-code` | A Claude Code session has finished or needs you | Needs hooks, see below |
| `claude-desktop` | A Claude desktop chat has finished or needs you. **Experimental** | `waiting_clears_with_notification` |

`file` is the simplest way to connect another program: have it create the file to turn the light on and delete it to turn it off.

## Tray menu

The tray icon blinks along with the keyboard, in the same colour. Between blinks it's a grey striped circle.

Right-click it to see what's blinking. Click an item to go to it:

- **Claude Code:** opens the session in the Claude desktop app. Terminal sessions are listed but can't be opened.
- **Transmission:** opens its web page.
- **Home Assistant:** opens the entity's history.
- **`url`:** opens the address.
- **Anything else:** opens the trigger's `link`, if it has one.

To see how a colour looks on the keyboard, choose **Test a color** and set its RGB or hex value. The light shows it until you close the window.

## Layer blinks

The NumLock light can blink when you switch layers, then turn off. Add this next to `triggers`, with the number of blinks for each layer. Layers you leave out don't blink:

```json
"layer_blinks": { "0": 1, "1": 2, "3": 3 }
```

NumLock itself doesn't change. This works for layer keys where you hold one key (`LT` in VIA) and press another (`DF`).

## Using VIA

All the lights pause while VIA is open, because VIA can't connect while another program is talking to the keyboard. They start again a couple of seconds after you close it or switch to another tab.

## Add your own source

Save a Python file in `.nova-kine-light\sources`. Its name becomes the source name, so this one, `low_disk.py`, is `"source": "low-disk"`:

```python
import shutil

EVERY = 60             # seconds between checks
REQUIRED = ("drive",)  # settings the trigger must have


def check(trigger):
    return shutil.disk_usage(trigger["drive"]).free < 20e9
```

Then add a trigger that uses it:

```json
{ "name": "disk", "source": "low-disk", "drive": "C:\\", "color": "#FFFF00" }
```

`check` gets the trigger's settings and returns `True` or `False`, or one of these states:

- `"idle"`: no light
- `"unread"`: the trigger's normal `severity`
- `"waiting"`: its `severity_waiting`, for something more urgent

Two more functions are optional. `menu(trigger)` returns the tray menu lines to show while the light is on, as `[(text, link or None)]`, and `clear()` runs when you choose **Clear lights**.

- After changing a source, save the config again to reload it.
- If `check` raises an error, the light stays off and the error goes to the log (tray icon > **Open log**).
- A file with the same name as a built-in source replaces it. The built-in ones in [sources](sources) are good starting points.

## Home Assistant

1. In Home Assistant, click your name, then **Security**, and create a long-lived access token.
2. Save it with your Home Assistant address as `.nova-kine-light\home-assistant.json`:

   ```json
   { "url": "http://homeassistant.local:8123", "token": "paste it here" }
   ```

3. Add triggers for the entities you care about:

   ```json
   { "name": "garage-open", "source": "home-assistant", "entity": "cover.garage", "is": "open", "color": "#FF0000" },
   { "name": "washer-idle", "source": "home-assistant", "entity": "sensor.washer_power", "below": 5, "color": "#00FFFF" }
   ```

The token gives full access to your Home Assistant, so keep that file private.

## Claude Code

The `claude-code` source needs hooks, which tell the light what each session is doing. To add them to Claude Code on Windows, install with:

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1 -ClaudeHooks
```

If you use Claude Code in WSL, run this there too, with your Windows user name:

```bash
python3 /mnt/c/Users/<you>/.nova-kine-light/app/claude_code_hook.py install
```

Use `uninstall` instead of `install` to remove them. Your original settings are saved as `settings.json.before-nova-kine-light`.

Then add the trigger:

```json
{ "name": "code", "source": "claude-code", "color": "#FF5400" }
```

A slow blink means a reply is finished, and looking at it turns the light off. A fast blink means Claude is waiting for you, and it stays on until you answer.

`claude-desktop` covers regular chats in the Claude desktop app. The app has no official way to report them, so this pieces it together from Windows notifications and the app's window, and a Claude update could break it. Finished replies are only noticed if your phone's Claude notifications are mirrored to Windows by Phone Link.

## How the LED works

You don't need this to use the light, but it's enough to write your own program from scratch.

The keyboard accepts VIA commands over raw HID: vendor ID `0x36B0`, product ID `0x3124`, usage page `0xFF60`. Send 32-byte reports, padded with zeros, with report ID 0:

| Bytes | What it does |
|---|---|
| `07 02 02 05` | Solid light. Send this once after connecting |
| `07 02 04 <hue> <saturation>` | Set the colour, each 0 to 255 |
| `07 02 01 <brightness>` | Set the brightness. 0 is off |

**Don't send the save command (`09 02`).** Without it, nothing is stored on the keyboard, and replugging it brings back its own lighting.

## Tests

These run anywhere with Python, without the keyboard:

```bash
python3 tests.py
```

## Licence

[MIT](LICENSE). This is an unofficial project, not affiliated with Luminkey or Anthropic.
