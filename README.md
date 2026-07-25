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

Volume wedges repeat while you sit on them, so you hold and watch the volume
slide instead of clicking eight times.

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

## Configuring

Everything is in `config.json`, read once at startup, so restart after editing.

A wedge looks like this:

```json
{ "label": "Downloads", "icon": "", "action": "launch",
  "target": "%USERPROFILE%\\Downloads" }
```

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

Extras on any wedge:

* `"repeat": true` fires over and over while you hover, at `"repeat_ms"`.
* `"focus": true` brings your default browser forward after opening a URL,
  which is otherwise a coin flip when it was already running behind other
  windows. Give it a list of executables to focus something else, for example
  `"focus": ["RobloxStudioBeta.exe"]`.

Icons are Segoe Fluent Icons codepoints, written like `""`. Emoji work too,
they just look busier next to each other.

The `theme` block covers size and colour. `radius` and `inner_radius` are
pixels, `inner_radius` being the dead zone in the middle. `submenu_dwell_ms` is
how long you rest on a submenu before it opens.

Six to eight wedges a ring is about right. Past that they get too narrow to hit
without looking at them.

## How it works

A low level keyboard hook (`WH_KEYBOARD_LL`) watches for the trigger and
swallows it. Everything else passes straight through.

The hook runs on its own thread with its own message loop and hands events to
the UI thread through a queue. It cannot share a thread with tkinter: tkinter's
`mainloop` releases the GIL while it blocks in the Windows message pump, and a
ctypes callback firing in that window runs with no valid Python thread state,
which takes the whole process down.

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
