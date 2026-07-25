# bananapie

A radial menu for Windows that opens when you hold a mouse side button.

![the menu](preview.png)

Right click is left completely alone. Plenty of radial menu tools hook the right
mouse button and swallow it, which breaks context menus in browsers, text
editors and games. This one never touches it. Instead you map a spare side
button on your mouse to a keyboard chord nothing else uses, and the app watches
for that one chord.

## Requirements

Windows, Python 3.10 or newer, and Pillow:

```bash
pip install pillow
```

## Setup

Clone the repo and run it:

```bash
pythonw radialmenu.py
```

`pythonw` runs it with no console window. Use `python` instead while you are
testing so you can see errors.

Then bind a side button to the trigger chord. In Razer Synapse: Mouse,
Customize, click the button you want (Button 4, the "back" button, is a good
one), pick Keyboard Function, then hold Ctrl and Shift and tap Q so the box
reads `CTRL + SHIFT + Q`. Save the profile. Synapse profiles are per
application, so put the binding on the profile you actually use.

Logitech, Corsair and the rest all have the same feature under some name. Any
software that can send a keystroke will work.

If that chord clashes with something, change it in both places: the button
binding, and the `trigger` block in `config.json`. If your mouse software can
send F13 through F24, use one of those with no modifiers at all. No physical
keyboard sends those keys, so nothing can collide with them.

### Starting with Windows

Put a shortcut to `pythonw radialmenu.py` in your startup folder. Press
Win+R and run `shell:startup` to open it.

## Using it

Hold the button, the ring appears at your cursor. Move onto a wedge, let go,
that action runs. Let go in the middle and nothing happens.

Wedges marked with three dots are submenus. Rest on one for about a third of a
second and it opens under your cursor, still holding the button. Rest in the
middle circle to go back up.

Volume wedges repeat while you sit on them, so you can hold and watch the
volume slide instead of clicking eight times.

## Clipboard history

The Clipboard wedge opens a ring of the last few things you copied. Pick one
and it gets pasted into whatever you were typing in.

This is bananapie's own history, not the Windows one. Windows only exposes
`Win+V` history through WinRT, and the whole point was to avoid that popup and
its focus problems. So the app watches the clipboard itself and keeps the last
8 text entries in memory. Nothing is written to disk, and the history is gone
when the app closes.

The menu window is created with `WS_EX_NOACTIVATE`, so it never takes focus off
your text box. Before pasting, the app puts focus back on the window that had
it when the ring opened.

## Configuring

Everything lives in `config.json`. It is read once at startup, so restart after
editing.

A wedge looks like this:

```json
{ "label": "Downloads", "icon": "", "action": "launch",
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

Useful extras on any wedge:

* `"repeat": true` fires the action over and over while you hover it, with
  `"repeat_ms"` controlling the rate. Good for volume.
* `"focus": true` brings your default browser forward after opening a URL,
  which is otherwise a coin flip if the browser was already running behind
  other windows. You can also give it a list of executables, for example
  `"focus": ["RobloxStudioBeta.exe"]`.

Icons are glyphs from Segoe Fluent Icons, the icon font Windows ships with.
Pass a codepoint like `""`. Emoji work too, they just look busier.

The `theme` block controls size and colour. `radius` and `inner_radius` are in
pixels, `inner_radius` being the dead zone in the middle. `opacity` is the
whole window. `submenu_dwell_ms` is how long you have to rest on a submenu
before it opens.

Six to eight wedges per ring is about right. Past that they get too narrow to
hit without looking.

## How it works

A low level keyboard hook (`WH_KEYBOARD_LL`) watches for the trigger chord and
swallows it so it never reaches the focused window. Every other key passes
straight through untouched.

The hook runs on its own thread with its own message loop, and hands events to
the UI thread through a queue. It cannot share a thread with tkinter: tkinter's
`mainloop` releases the GIL while it blocks in the Windows message pump, and a
ctypes callback that fires during that window runs with no valid Python thread
state, which kills the process instantly.

The ring is drawn with Pillow at four times scale and downsampled, because the
tkinter canvas has no antialiasing and the wedge edges come out visibly
stepped. It is a borderless, topmost, colour keyed window.

## Known issues

A low level hook can only send input to windows at the same privilege level. If
you want the menu to work over something running as administrator, run
bananapie as administrator too.

`keys` actions release Ctrl, Alt, Shift and Win before firing, because the
trigger's own modifiers are still physically held down when the wedge runs. If
you were holding Shift for your own reasons at that moment, it gets dropped.
Using an F13 to F24 trigger avoids this entirely, since there are no modifiers
to clear.

Some anti cheat software takes a dim view of global keyboard hooks. This one
only swallows a single chord and injects input when you pick something, but
that is worth knowing before you run it under a competitive game.
