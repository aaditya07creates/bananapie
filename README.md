# bananapie

A radial menu for Windows. Hold a shortcut, flick the mouse, let go.

![the menu](preview.png)

Everything you reach for a dozen times a day, one gesture away at your cursor:
volume, clipboard history, screenshots, apps, folders, whatever you put in it.
Nested rings, actions that repeat while you hold them, and a clipboard you can
paste from without ever leaving the text box you are typing in.

It draws at four times scale and downsamples, so the wedges are properly
antialiased instead of the stair stepped arcs you usually get out of tkinter.
Icons come from Segoe Fluent Icons, the font Windows already ships with.

Pure standard library plus Pillow. No installer, no service, one file.

## Requirements

Windows, Python 3.10 or newer, and Pillow:

```bash
pip install pillow
```

## Setup

```bash
pythonw radialmenu.py
```

`pythonw` runs it with no console window. Use `python` while you are setting it
up so you can see errors.

The menu opens on a keyboard shortcut, `Ctrl+Shift+Q` out of the box. Change it
in the `trigger` block of `config.json` to anything you like. The app claims
that one chord and swallows it so it never reaches whatever you are using, and
leaves every other key alone.

I trigger mine from a side button on my mouse, bound in Razer Synapse to send
`Ctrl+Shift+Q` (Mouse, Customize, click the button, Keyboard Function). Any
mouse software that can send a keystroke will do the same, and if your mouse
software can send F13 through F24, use one of those with no modifiers. No
physical keyboard sends those keys, so nothing can ever collide with them.

### Starting with Windows

Put a shortcut to `pythonw radialmenu.py` in your startup folder. Win+R,
`shell:startup`.

## Using it

Hold the shortcut and the ring appears at your cursor. Move onto a wedge, let
go, that action runs. Let go in the middle and nothing happens.

Wedges marked with three dots are submenus. Rest on one for about a third of a
second and it opens under your cursor while you are still holding. Rest in the
middle circle to go back up a level.

Volume wedges ramp while you sit on them, so you hold and watch the volume
slide instead of clicking eight times. They wait a moment before starting, so
passing over one on your way somewhere else does not touch your volume. A quick
press and release gives exactly one step.

### The tray icon

bananapie sits in the tray while it runs. Left click opens the ring at your
cursor, right click gives you Open menu, Reload config and Quit.

## Clipboard history

The Clipboard wedge opens a ring of the last few things you copied. Pick one
and it lands in whatever you were typing in.

This is bananapie's own history rather than the Windows one, which is only
reachable through WinRT. The app watches the clipboard and keeps the last 8
text entries in memory. Nothing touches disk, and the history clears when the
app closes.

The window is created with `WS_EX_NOACTIVATE` so it never takes focus off your
text box, and the app restores focus to whatever window had it before pasting.
No popup to dismiss, no clicking back into the field.

## Making it yours

Everything lives in `config.json`. Save the file and the ring rebuilds within a
second, no restart needed. If you typo the JSON, bananapie keeps running on the
last good config and writes the reason to stderr.

### Adding a wedge

A wedge is one object in the `items` list. This is the whole shape of it:

```json
{ "label": "Downloads", "icon": "", "action": "launch",
  "target": "%USERPROFILE%\\Downloads" }
```

`label` is the text under the icon, `action` is what kind of thing it does, and
`target` is what it does it to. Wedges are laid out clockwise starting from
straight up, so the order in the list is the order around the ring.

Six to eight wedges a ring is about right. Past that they get too narrow to hit
without looking at them, which defeats the point.

### What a wedge can do

| action | what `target` means |
| --- | --- |
| `launch` | a file, folder, URL or shortcut. Environment variables are expanded |
| `shell` | a command line, run through the shell |
| `keys` | a chord to send, like `ctrl+c` or `alt+tab` |
| `system` | one of the built ins listed below |
| `menu` | nothing. Put the child wedges in an `items` list instead |
| `clipboard_history` | nothing. This wedge becomes the clipboard ring |

Built in `system` targets: `volumeup`, `volumedown`, `volumemute`, `lock`,
`sleep`, `screenshot`, `clipboard`, `taskmanager`, `showdesktop`, `emoji`.

A few worked examples:

```json
{ "label": "Discord", "action": "launch",
  "target": "%LOCALAPPDATA%\\Discord\\Update.exe --processStart Discord.exe" }

{ "label": "Project", "action": "launch", "target": "D:\\code\\myproject" }

{ "label": "Docs", "action": "launch", "target": "https://docs.python.org",
  "focus": true }

{ "label": "Close tab", "action": "keys", "target": "ctrl+w" }

{ "label": "New note", "action": "shell", "target": "notepad.exe" }
```

For `keys`, chain anything with `+`: modifiers are `ctrl`, `alt`, `shift` and
`win`, and the rest can be letters, digits, `f1` through `f24`, or names like
`enter`, `tab`, `esc`, `space`, `delete`, `home`, `pageup`, and the arrow keys.

### Building a submenu

Give a wedge `"action": "menu"` and a list of children. It can nest as deep as
you want, though two levels is usually plenty.

```json
{
  "label": "Window", "icon": "", "action": "menu",
  "items": [
    { "label": "Snap left",  "action": "keys", "target": "win+left" },
    { "label": "Snap right", "action": "keys", "target": "win+right" },
    { "label": "Maximise",   "action": "keys", "target": "win+up" },
    { "label": "Close",      "action": "keys", "target": "alt+f4" }
  ]
}
```

You never click a submenu. Rest on it while holding and it opens under your
cursor, so the whole thing stays one gesture. Rest in the middle to back out.

### Extras on any wedge

`"repeat": true` fires the action over and over while you hover it, at
`"repeat_ms"` milliseconds apart. Good for volume, brightness, zoom.

```json
{ "label": "Zoom in", "action": "keys", "target": "ctrl+=",
  "repeat": true, "repeat_ms": 120 }
```

`"focus"` brings a window forward after launching. `true` means your default
browser, which is otherwise a coin flip when it was already running behind
other windows. A list of executables focuses something else:

```json
{ "label": "Studio", "action": "launch", "target": "...\\Roblox Studio.lnk",
  "focus": ["RobloxStudioBeta.exe"] }
```

### Icons

Icons are single characters from Segoe Fluent Icons, written as a codepoint
like `""`. Emoji work too, they just look busier sitting next to each other.

To find one, open Character Map, pick Segoe Fluent Icons (or Segoe MDL2 Assets
on Windows 10), and browse the private use area from E700 onwards. Copy the
character straight into the config, or write the escape.

Leave `icon` out entirely and the label is centred in the wedge on its own,
which reads fine for text heavy rings.

### Look and feel

The `theme` block:

| key | what it does |
| --- | --- |
| `radius` | outer radius of the ring in pixels |
| `inner_radius` | the dead zone in the middle, where releasing cancels |
| `wedge`, `wedge_active` | wedge colour, and the colour of the hovered one |
| `outline`, `text`, `text_active` | divider and label colours |
| `opacity` | whole window, 0 to 1 |
| `font_size`, `icon_size` | label and icon size in pixels |
| `submenu_dwell_ms` | how long you rest on a submenu before it opens |
| `repeat_delay_ms` | how long before a repeating wedge starts ramping |
| `clip_chars` | how much of each clipboard entry to show |

### The trigger

```json
"trigger": { "key": "q", "modifiers": ["ctrl", "shift"] }
```

`modifiers` can be any of `ctrl`, `alt`, `shift`, `win`, or empty. Avoid
`ctrl+alt` combinations: on many keyboard layouts that is AltGr, and the
combination already types a character.

## How it works

A low level keyboard hook (`WH_KEYBOARD_LL`) watches for the trigger and
swallows it. Everything else passes straight through.

The hook runs on its own thread with its own message loop and hands events to
the UI thread through a queue. It cannot share a thread with tkinter: tkinter's
`mainloop` releases the GIL while it blocks in the Windows message pump, and a
ctypes callback firing in that window runs with no valid Python thread state,
which takes the whole process down.

The tray icon gets a third thread for the same class of reason. `TrackPopupMenu`
blocks while its menu is open, and a thread that is blocked cannot service a low
level hook, which Windows quietly responds to by removing it.

## Known issues

A low level hook can only send input to windows at the same privilege level. To
use the menu over something running as administrator, run bananapie as
administrator too.

`keys` actions release Ctrl, Alt, Shift and Win first, because the trigger's
own modifiers are still physically held when the wedge fires. If you were
holding Shift for your own reasons at that moment, it gets dropped. An F13 to
F24 trigger avoids this, since there are no modifiers to clear.

Some anti cheat software takes a dim view of global keyboard hooks. This one
only swallows a single chord, but it is worth knowing before running it under a
competitive game.
