# Keyboard and mouse

- Menu items show their keys. The tables list every default binding, also of functions without a menu item.
- Every key can be changed: see the last section.
- `KeyPad` is the numeric keypad: `KeyPadHome` is its Home key.
- `BackMouse` and `ForwardMouse` are the mouse's thumb buttons.
- `BackKey` and `ForwardKey` are the Back and Forward keys some keyboards have.
- Two fingers spread apart or pinched together on a touchpad or a touch screen zoom in or out.

## Opening files and moving from page to page

Function | Binding
---------|--------
Open file | CTRL+O
Show the library, or give the pages back | CTRL+L
Search the library's covers, while the library is shown | CTRL+F
Close file | CTRL+W
Next page | PageDown, KeyPadPageDown, LeftMouse, ForwardMouse
Previous page | PageUp, KeyPadPageUp, Backspace, BackMouse, ALT+RightMouse
Page to the right | ALT+Right, ALT+KeyPadRight
Page to the left | ALT+Left, ALT+KeyPadLeft
Forward ten pages | SHIFT+PageDown, SHIFT+KeyPadPageDown, SHIFT+LeftMouse
Back ten pages | SHIFT+PageUp, SHIFT+KeyPadPageUp, SHIFT+Backspace, SHIFT+RightMouse
Ten pages to the right | SHIFT+ALT+Right, SHIFT+ALT+KeyPadRight
Ten pages to the left | SHIFT+ALT+Left, SHIFT+ALT+KeyPadLeft
Forward only one page (in double page mode) | CTRL+PageDown, CTRL+KeyPadPageDown
Go back only one page (in double page mode) | CTRL+PageUp, CTRL+KeyPadPageUp, CTRL+Backspace
One page to the right (in double page mode) | CTRL+Right, CTRL+KeyPadRight
One page to the left (in double page mode) | CTRL+Left, CTRL+KeyPadLeft
First page | Home, KeyPadHome
Last page | End, KeyPadEnd
Go to page | G
Back to the page a jump left | CTRL+[, BackKey
Forward again to the page Back left | CTRL+], ForwardKey
Next book | CTRL+SHIFT+N
Previous book | CTRL+SHIFT+P
Books in library order | CTRL+SHIFT+L
Next folder | CTRL+N
Previous folder | CTRL+P

In manga mode the page to the right is the previous one, the page to the left the next. PageDown and PageUp always go forward and back.

A plain LeftMouse turns no page where "Flip pages with a left click" is off, under Navigation in the preferences. A double LeftMouse then enters or leaves fullscreen.

## Reading and scrolling

Function | Binding
---------|--------
Scroll down | Down, KeyPadDown
Scroll up | Up, KeyPadUp
Scroll left | Left, KeyPadLeft, MouseWheelLeft
Scroll right | Right, KeyPadRight, MouseWheelRight
Scroll by dragging the page | LeftMouse
Smart scroll down | Space, MouseWheelDown
Smart scroll up | SHIFT+Space, MouseWheelUp
Inverse direction of smart scrolling | X
Align the page to a corner, an edge or the centre | KeyPad1 to KeyPad9, as the keys lie
Show magnifying lens | L, MiddleMouse
Show page information | TAB

- The wheel scrolls smartly only with "Use smart scrolling" on; otherwise by a fixed number of pixels.
- Two pages side by side that scroll down only: smart scrolling reads the first to its bottom, then the second from its top. The wheel waits there as it does before a page turn. A wide page shown alone in double page mode is read the same way.
- Tilted, or swiped sideways on a touchpad, it scrolls across a wide page and turns it at the side, like the arrow keys.

## The view

Function | Binding
---------|--------
Toggle fullscreen mode | F, F11
Leave fullscreen mode | Escape
Toggle double page mode | D
Toggle manga mode | M
Toggle continuous mode | V
Toggle slideshow mode | F5
Pause or resume an animated page | P
Play an animated page faster | ]
Play an animated page slower | [
Best fit mode | B
Fit width mode | W
Fit height mode | H
Fit size mode | S
Manual zoom mode | A
Stretch small images | Y
Crop borders | O
Zoom in | Plus, KeyPadAdd, Equal, CTRL+Plus, CTRL+Equal, CTRL+KeyPadAdd, CTRL+MouseWheelUp
Zoom out | Minus, KeyPadSubtract, CTRL+Minus, CTRL+KeyPadSubtract, CTRL+MouseWheelDown
Reset zoom | CTRL+0, KeyPad0, CTRL+KeyPad0
Rotate 90 degrees clockwise | R
Rotate 90 degrees anticlockwise | SHIFT+R
Keep transformation between pages | K
Invert image colours | CTRL+I
Show/hide thumbnails | F9
Hide/show all UI elements | I, CTRL+M

- Over the library, F9 shows and hides the list of collections, as the covers' "Collection list" does.
- "View → Toolbars → Thumbnails" is greyed while the library or the archive editor has the pages' place, since the thumbnails are hidden there.
- Over a book, Escape, CTRL+W and "File → Close" give the pages back, and the book stays open.

To quit with Escape, give it to Quit in the editor below. While pages are picked out, Escape first puts them all back, whatever it is bound to; then, while the Enhance image card is up, it closes the card.

## Other functions

Function | Binding
---------|--------
Preferences | F12, CTRL+comma
Manual | F1
Keyboard shortcuts | CTRL+?
Archive comments | C
Properties | ALT+Return, ALT+KeyPadEnter
Enhance image | E
Write the changes to the pages into the archive | CTRL+S
Save currently opened image | CTRL+SHIFT+S
Reload currently opened directory or archive | CTRL+R, CTRL+SHIFT+R
Pick a page out, or put it back | CTRL+LeftMouse
Mark a page to swap, or swap it with the marked one | CTRL+SHIFT+LeftMouse
Swap two pages side by side | CTRL+SHIFT+LeftMouse dragged onto the other page
Delete the page or the file | Delete, KeyPadDelete
Delete the file permanently | SHIFT+Delete, SHIFT+KeyPadDelete
Rename page | F2
Rename archive | SHIFT+F2
Edit archive | CTRL+E
Undo | CTRL+Z
Redo | CTRL+Y, CTRL+SHIFT+Z
Copy the page, or both pages in double page mode | CTRL+C
Add bookmark | CTRL+D
Edit bookmarks | CTRL+B
Open the page's menu | RightMouse, Menu, SHIFT+F10
Quit program | CTRL+Q
Quit and resume later | CTRL+SHIFT+Q
Execute first, second, … external command (see [External commands](external-commands.md)) | 1 to 9

- Delete removes the pages picked out with CTRL+LeftMouse; with none picked out, it asks before moving the file to the trash.
- SHIFT+Delete, or "File → Delete permanently", asks before deleting the file permanently, without the trash; pages picked out are removed as Delete removes them.
- Where the trash would refuse the file, Delete asks to delete it permanently instead.
  - GLib keeps no trash on a folder bind-mounted from another partition, or on a tmpfs such as /tmp, unless the mount has the option `x-gvfs-trash`.
  - In the Flatpak the desktop moves the file to the trash, so a refusal shows only once Delete has tried, with the same offer.
- F10 puts the keyboard on the menu bar, which cannot be changed. Left and Right go along it, and Down, Return or Space open a menu.
  - Meanwhile the other keys are the menu bar's, except those with CTRL or ALT.
  - Escape goes back to the page, the library or the editor. So does a menu that closes, however it was opened.
- In the library, the archive editor and the Enhance card, Tab and SHIFT+Tab move the keyboard to the next or previous thing in it, and round again; they show no page information there.

These functions have no key until you give them one (see the last section):

Group | Functions
------|----------
Rotate and flip | Rotate 180°, Flip horizontally, Flip vertically
Auto-rotate | Never auto-rotate, the two rotations under "Auto-rotate by height", the two under "Auto-rotate by width"
Bars | Menubar, Toolbar, Statusbar, Scrollbars
Pages | Title page alone, Print page, Random page
Books | Open containing folder, Random book in the folder, Shuffle books
Free up space | Make pages smaller without loss…, Shrink oversized pages…, Repack as ZIP…
Page on screen | Skip this page, Show this page alone, Cover in the library, Save rotation to file, Remove bookmark, Delete page: what the page's right-click menu does, for the page on screen
Edit | Undo all, Put back pages picked out (Escape also puts them back)

## The archive editor

The editor (CTRL+E) uses the main window's keys for its commands, so a key changed in the Shortcuts tab changes in the editor too. Its menus show the keys.

Editor command | Default key | Takes the key of
---------------|-------------|-----------------
Rename the selected page or comment file | F2 | Rename page
Remove what is selected | Delete, KeyPadDelete | Delete the page or the file
Copy the selected pages, as files | CTRL+C | Copy the page
Save the selected page as… | CTRL+SHIFT+S | Save currently opened image
Undo, Redo | CTRL+Z; CTRL+Y, CTRL+SHIFT+Z | Undo, Redo
Undo all | none | Undo all

These keys are the editor's own and cannot be changed:

Editor command | Key
---------------|----
Paste after the selected page | CTRL+V
Select all pages | CTRL+A
Move the focus without changing the selection; add the focused page to it | CTRL+arrow keys; CTRL+Space
Move the selected pages one place, one row, to the start or to the end | ALT+Left or ALT+Right, ALT+Up or ALT+Down, ALT+Home, ALT+End
Show the focused page in the main window and close the editor | Return, KeyPadEnter
Open the menu of the list with the focus | Menu, SHIFT+F10
Close the editor | Escape

## Changing keys

- The preferences' Shortcuts tab lists every function by group, with a column per key. The groups follow the menu bar, File first, and are open. The field above the list narrows it to the functions whose name or key holds what you type.
- Click a key and press the new combination. Backspace or Delete clears it; Escape keeps it. With SHIFT, CTRL or ALT, these keys are bound like any other.
- A combination belongs to one function only: giving it to one takes it off any other, and the line under the list says which.
- A function's right-click menu (or the Menu key) has "Reset to default keys", which gives that function its own keys back and takes them off any other. "Reset keys" under the list does it for every function, once asked.
- The bindings live as JSON in `keybindings.conf`, in MComix' [settings folder](troubleshooting.md#settings-and-data). MComix rewrites it on every change and on quitting, so edit it by hand only while MComix is closed.
- A file MComix cannot read is renamed `keybindings.conf.broken`, and the default keys are used.
