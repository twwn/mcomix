# Opening books: the file chooser

![The Open dialog with a search typed and the preview of the selected book](images/mcomix-open.avif)

<sub>The pages are from "The Potion of Flight", episode 1 of [Pepper&Carrot](https://www.peppercarrot.com/) by David Revoy, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), scaled down.</sub>

"File → Open…" and the library's "Add…" list files in a browser of MComix' own, with a preview beside it.
Saving a page, the editor's "Save as" and "Import", "Move to → Other folder…" and choosing a folder use the desktop's own file dialog instead.

## Places

The places on the left are:

- recent files, newest first, unless the desktop's privacy settings turn them off; each shows when it was used and its folder from the home folder down;
- the home folder and the desktop's usual folders;
- the bookmarks the desktop keeps, also as another program changes them while the file chooser is open;
- drives and network shares that are mounted, and drives that are not, which are mounted when chosen;
- the whole computer, which on Windows is each drive.

A right click on a place, the menu key or SHIFT+F10 offers these:

- rename or remove a bookmark;
- bookmark another place;
- copy the location;
- unmount or eject a drive.

A folder dropped on the places is bookmarked.

Key | Does
----|-----
ALT+P | Moves the focus to the places
ALT+1 to ALT+0 | Go to the first ten bookmarks
ALT+R | Goes to the recent files
ALT+Home | Goes to the home folder
ALT+D | Goes to the desktop folder, where there is one other than the home folder

## Folders and going back

The buttons above the list are the folders down to the one shown.
They start at the home folder for a folder in it.
For a folder on a mounted drive or share they start at its name.
Going up keeps the buttons below, so you can go back down.

Key | Does
----|-----
ALT+Up | Goes up one folder
ALT+Down | Goes back down one folder
ALT+Left, or the mouse's back button | Goes back to the place shown before, with the folder left selected where it is the one above
ALT+Right, or the mouse's forward button | Goes forward again

## Typing a path

Key | Does
----|-----
CTRL+L, or typing `/`, `~` or `.` outside a text field | Takes a path typed in, or a `file://` location pasted
CTRL+L again | Goes back to the folder buttons
CTRL+V outside a text field | Takes the path copied
Tab | Completes the name as far as the names under it agree, as a shell does
Enter, or Open | Shows a folder or opens a file

A file picked in the list is named in the path while it is shown.
The name goes again where several files are picked, or a folder.
A folder that cannot be read says why in the list.

## Search

Typing a letter into the list, CTRL+F, ALT+S or the magnifier beside the folder buttons starts a search.
It takes the place of the list until ESC, the same key again or the magnifier ends it.

- The folder shown is filtered at once.
- Then the folders under it are searched too, eight levels down, up to 2000 files.
- The search does not go into another drive, mount or btrfs subvolume.
- Each word is looked for on its own, in any order, case and accents aside: "batman 01" finds "Batman - 01".
- Down goes from the search into what it found. Up off the top row goes back to the search.

## View and sorting

- The button beside the folder buttons shows the files as a grid of large icons, or thumbnails where the desktop keeps them, and back as a list.
- A right click on a column heading shows or hides the Size and Type columns, and the time beside the date under Modified.
- The menu at the bottom picks which files are listed. A folder is always listed.
- The next file chooser opens the same way, sorted the same, with hidden files shown or not.
- Where GTK is installed with its settings, its own file dialogs share these choices.

## Open, select and drag

- A double click or Enter on a file opens it, and on a folder goes into it.
- CTRL or SHIFT select several files. Open, or Enter on one of them, opens them as one book of just those.
- A folder dropped on the list is shown.
- A file dropped there is selected in its folder, and so are the others dropped from that folder.
- A file dragged out of the list is copied, with the other selected files where it is one of them.
- It can be dropped into a file manager, into a text field as its path, or onto the places.

## The right-click menu

A right click on the list, the menu key or SHIFT+F10 offers these for the files selected, or else the folder shown.

Entry | Does
------|-----
Visit File | Goes to where a file found or recent is
Open With File Manager | Shows a file or folder selected in its folder, or opens the folder shown
Copy Location | Copies the location
Add to Bookmarks | Adds a folder, or a file's folder, to the places
Rename | Renames the file selected
Move to Trash | Sends the files selected to the trash
Delete | Deletes the files where they cannot go to the trash
Show Hidden Files (CTRL+H) | Shows or hides hidden files
Sort Folders Before Files | Lists folders first

"Delete" asks first for each file, with "Cancel" as the default.
"Show Hidden Files" and "Sort Folders Before Files" are kept for the next file chooser.

## The preview

The preview shows:

- name and size, then a picture's size in pixels, or a book's page count and archive type;
- for a book whose file list is encrypted, its type alone; no password is asked;
- for an encrypted book, a padlock; for a file that will not load, the picture MComix shows for one;
- for a folder, its first picture, its name and its page count.

Back to [Reading](reading.md#opening-books).
