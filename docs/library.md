# Library

The library files books in collections and shows their covers in the main window, in the place of the pages.
A book is an archive in any format MComix opens.
A folder of images cannot be added as a book.

- While no book is open, the main window shows the library: see [below](#while-no-book-is-open).
- Over a book, "File → Library", CTRL+L or the toolbar's first button shows the library; the item is ticked while it is shown.
- Escape, CTRL+L again, CTRL+W, "Back to the book" at the top of the covers' menu or a book opened gives the pages back. CTRL+W leaves the book open there.
- Meanwhile the menu bar's commands on the book or page out of sight are grayed, their keys with them: turning and transforming the page, "Copy", "Save page as…", "Print…", "Delete", "Move to", "Rename archive…", "Properties", comments, "Open with" and "Open containing folder". "Free up space…" is left out of "File", as for a book it does not apply to. The covers' menu has these for the selected books.
- Over the covers the F and I keys type into the search. So in fullscreen the top of the covers' menu also offers "Leave fullscreen" (F11), and while the bars are put away, "Hide all" (CTRL+M), ticked, to bring them back. F11 and CTRL+M work over the covers too.
- In the search field, Escape first empties the search.

## The library's bar

A bar above the covers holds what acts on the library and on how its covers are shown; the covers' right-click menu holds what acts on the selected books.

| Control | Does |
|---|---|
| "Collection list" (F9) | Hides the list of collections and shows it again |
| "Add…", "Watched folders…" | See [Add books](#add-books) and [Watched folders](#watched-folders) |
| The search button (CTRL+F) | Opens and closes the search field: see [Find a book](#find-a-book) |
| "View options" (the button at its end) | "Collection" picks the collection on show, also with the list hidden; "Reading state", "Select books", "Sort" and "Cover size": see below |

Hide all (CTRL+M) puts it away with the other bars. An empty library shows no bar.

![The library in the main window, with the list of collections and the bar above the covers](images/mcomix-library.avif)

<sub>The covers are from "The Potion of Flight", episode 1 of [Pepper&Carrot](https://www.peppercarrot.com/) by David Revoy, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), scaled down.</sub>

Other pages on books in the library:

- [Free up space](free-up-space.md): make books smaller on disk.
- [Find duplicates](duplicates.md): find copies of a book.

## Collections

The list of collections shows on the left. F9, or "Collection list" in the library's bar, hides it and shows it again.
"Collection" in the bar's "View options" picks one without it.
The selected one's books are shown, with those of the collections under it.

| Collection | Holds |
|---|---|
| "All books" | Every book |
| "Recent" | The books that are read, not books dragged onto it |
| "Bookmarks" | The books a bookmark is in. A book joins with its first bookmark and leaves with its last. |
| "Folders" | The books in the watched folders, listed while a folder is watched. Under it, each watched folder and the folders inside that hold books, by name. Each shows the books inside it at any depth; the window's title gives its path. |

The library shows the collection last picked; with none, "Recent", or "All books" where nothing has been read.
Shown over a book, or once a book closes, it selects that book's cover where the collection on show holds it, and scrolls to it.
A cover's tooltip names its book's file; the status bar tells more of the selected book (below).

### Add books

- "Add…", in the library's bar, adds books to the collection on show.
- Files dropped from a file manager onto the covers are added to the library, and to the collection shown where it is one of your own. Dropped onto a collection in the list, they are added to it. Dropped on a page, they open.
- Under "All books", "Recent", "Bookmarks" or "Folders" they join no collection.
- An empty collection says so in place of the covers; one of your own says how books get in.
- An empty library shows, in place of the covers, "Open…" to read a book, "Add…" and "Watched folders…". Files dropped there are added as on the covers.
  - A right click there offers what the top of the covers' menu does, where it applies: "Back to the book", "Leave fullscreen" and "Hide all".
  - A right click on the page of an empty collection, or of "No books match", opens the covers' menu.
- A book is its file. A symbolic link to a book the library holds, or another name of its file (a hard link), adds no second book.
- The path added first is kept. The book's last page read is found through either path.
- A book that cannot be read, or one with no picture in it (an archive of videos, say), is not added. A message over the covers names it.
- A RAR book in volumes is added as its first volume. Deleting, moving or renaming the book takes all of its volumes.
- An encrypted book is added without asking its password. Its cover is a padlock; the password is asked when it is opened.

### File books in collections

Drag books onto a collection:

- From the collection on show, they move there.
- From "All books", they are added and stay where they were.
- With CTRL held, they are copied: they stay in the collection on show as well.

A drag that starts on a selected cover takes every selected book.
One that starts on another cover takes that book alone.

Without dragging, use the books' right-click menu:

| Entry | Does |
|---|---|
| "Add to collection" | Files the selected books in a collection and leaves them where they were |
| "Move to collection" | Also takes them out of the collection on show. Not offered in "All books". |

Each lists every collection but the one on show and "Recent", one under another as "Box / Inner".
"New collection…" asks for a name and files the books in the collection made.
A name refused is said in a message over the covers.

### Organize collections

Drag a collection onto another to file it there, to any depth.
Dropped on the edge of a row, it goes beside that collection.

Right-click a collection for:

| Entry | Does |
|---|---|
| "Add…" | Adds books to it |
| "New collection…" | Makes a collection, asking its name |
| "Rename…" | Renames it (F2) |
| "Duplicate" | Makes a copy beside it, holding every book it shows |
| "Clean up" | Drops books whose files are gone: see below |
| "Relocate…" | Follows a folder of books that was moved: see below |
| "Remove" | Removes it (Delete), once asked: which books it held, and in which order, cannot be brought back. The books stay in the library, and the collections under it move to the top. |

### Clean up missing books

"Clean up" drops books whose files are gone from a drive that is connected, even where their whole folder was deleted.

- Books on a drive not connected are kept. The status line says how many.
- A drive is known by where it is mounted (on Windows, its letter) and by its serial number or UUID. Another drive under the same letter or folder takes nothing, also where it holds books of the library itself.
- Where Linux does not tell the UUID, as for exFAT and NTFS drives on a system without udev, a drive is known by its device number and the books last found on it. Two such drives used in turn at the same place can then be taken for one another.
- A folder moved away is gone too: use "Relocate…" first.
- Where the library holds a book twice, through a link added before links were taken for their books, it offers to join the two. The path added first stays, with the collections of both and the later page read.

### A folder that moved

The library holds a book by its path.
A folder moved or renamed outside MComix leaves its books without their files.

"Relocate…", in the collections' right-click menu, asks for the folder the books were in and the folder they are in now.

- Every book the library holds under the old folder follows, at any depth, whichever collection it is in.
- The books keep their collections, covers, bookmarks, the page they were left at, and the pages skipped, shown alone or turned.
- Watched and excluded folders under the old folder follow too.
- Where the missing books share one folder and no book in it is left, that folder is filled in.
- A book the library already holds at the new place stays where it was.

## While no book is open

![The covers in the main window while no book is open](images/mcomix-covers.png)

<sub>Covers drawn for this picture, one selected, in the pitch-black color scheme.</sub>

While no book is open, the main window shows the library.
[Preferences](preferences.md) turns this off; CTRL+L then shows it.

- The cover of the book last closed is picked out, else the first. The arrow and page keys move among them.
- The window's title names the collection on show, as "Recent – Library".

## Find a book

- The search field shows the books whose name or path contains every word typed, case aside.
- It searches as soon as the typing pauses, or at once on Enter. Its clear button shows every book again.
- CTRL+F, or the search button in the library's bar, opens the field over the top of the covers, centered, where it moves no cover.
- Typing over the covers opens it too, and searches for what is typed. Keys with CTRL or ALT, the function keys, Escape, Enter and the arrows keep their meaning there.
- Over "Recent" it looks among every book, and "Recent" comes back once the search is emptied.
- The choice beside the field shows all books, or only the unread, started or finished ones. "Reading state" in the bar's "View options" is the same choice.
- It holds together with the search, in every collection, and stays when the field is closed.
- When the search and the choice let no book through, "No books match" stands in the covers' place, with "Show all books", which empties the search and shows all books again.
- A book left past its first page is started. One left on its last page is finished.

## Covers and what they show

### Choose a book's cover

A cover is the book's first picture, or the first one named "cover" or "front".
Pictures named "credit" or "banner" are passed over.

To choose another, open the book, right-click the page and tick "Cover in the library".
The book is not changed.
Untick it there to go back.

### What a cover shows

- A book read to its last page has a tick on its cover.
- A selected cover has a ring round it and a line of the accent color over its edge.
- The covers are shown on the ground of the color scheme (Preferences, Theme).
- A book whose file is not there, as on a drive not connected, has its cover drawn in gray and faded.
- Showing the covers looks again. A book that has come back is drawn as before.

### Mark books read or unread

"Mark as read" in the books' right-click menu gives the selected books the tick.
"Mark as unread" takes it away, with the page they were left at.
The menu offers only what would change a selected book: no "Mark as read" where all are finished, no "Mark as unread" where none was started.

### The line in the status bar

What the library says of its books is in the main window's status bar, while that is shown:

- With one book selected: its name; the page it was left on, or its page count; its size; when it was finished, if it was; its folder.
- With several selected: how many, their pages and size together, and how many are started and finished.
- With none selected, it counts the books on show: how many, how many started and finished, the pages read, and when the last was read.
- While books are dragged over the collections, it says what the drop would do.

### Messages

What the library has done, such as how many books were added or removed, is said in a message at the bottom of the covers, in the middle. It moves no cover and shows in fullscreen too.

- It goes after five seconds, or by its close button. While the pointer is over it, or after a click in its text, it stays.
- Its text can be selected and copied.
- One that says what could not be done, such as a book that could not be added or a library file that can only be read, stays until it is closed or the library is left.
- One that comes while the pages are shown, from a watched folder say, waits for the library to be shown.

### Sort and size

"Sort", in the bar's "View options", orders by name, full path, file size, pages, date added, date modified (the file's own date), last read or by hand.

- Books never read come last under "Last read".
- Books whose file is gone come last under "Date modified".
- "Descending" puts the latest read first.

"Cover size" sets how large covers are drawn.

- "Custom…" asks for any size from 20 to 500 pixels.
- The zoom keys, such as + and -, and "View → Zoom" step through the sizes; CTRL+0, "Normal size", goes back to Normal.

## Open books

- A double click or Enter opens a book.
- Enter on one of several books picked out opens them all as one book, as "Open" does.
- A middle click on a cover starts a second MComix on that book, as "Open in a new window" in the right-click menu does for the one book selected.
- A book opened gives the pages their place back.
- Drag books onto a main window to open them there, from the covers of another main window, also between two running MComix.

### The next and previous book

A book opened from the library is one of the books shown.
The next and previous archive are the next and previous of those, in the order shown, not of its folder.
Past the last one shown there is no next.

Reopened at the next start, by "Reopen the last book read" or "Quit and resume later", it still walks those books.
Opened any other way, a book walks its folder.

To walk the folder instead:

- CTRL+Enter opens the selected book as if it were opened from its folder: the next and previous archive are those of its folder, in natural order.
- CTRL and a double click, or "Open among its folder's books" in the right-click menu, open a cover so.
- A middle click does the same in a second MComix.
- "Go → Books in library order" (CTRL+SHIFT+L) switches between the two once the book is open.

## Manage books

Right-click the books for these entries:

| Entry | Does |
|---|---|
| "Open" (Return) | Opens the selected books |
| "Mark as read", "Mark as unread" | See above |
| "Add to collection", "Move to collection" | See above |
| "Copy" (CTRL+C) | Puts the books on the clipboard, for a file manager to paste, with their paths; one book's cover too |
| "Move to" | Moves the selected books into another folder: see below |
| "Rename…" (F2 or SHIFT+F2) | Renames a single book's file: see below |
| "Remove" | Takes books out: see below |
| "Free up space" | "Make books smaller…" and "Find duplicates": see [Free up space](free-up-space.md) and [Find duplicates](duplicates.md) |
| "Open with" | Runs an [external command](external-commands.md) on the selected books; shown once commands are set up |
| "Open containing folder" | Shows a single book in the file manager |
| "Properties" (ALT+Return) | Describes the selected books: see below |

### Rename a book

"Rename…" renames a single book's file, as "Rename archive…" in the main window does.

- The library, bookmarks and the page it was left at follow it.
- A bookmark named by the old name takes the new one.
- The book being read is reopened under its new name.

### Move books to another folder

"Move to" moves the selected books into another folder.
It offers the folders the main window's "Move to" offers.

- What is recorded of each book follows it, and the book being read is reopened where it landed.
- A book in that folder already stays where it is.
- Where one book stays because a file there holds its name, the message offers "Rename" and "Replace", as in the main window.

### Remove books

The "Remove" submenu holds four ways to take books out, and "Clean up":

| Entry | Does |
|---|---|
| "Remove from this collection" | Takes the books out of the collection on show. Delete does the same; under "All books" it does nothing. |
| "Remove from the library" | Takes them out of the library and leaves their files |
| "Remove and move to the trash" | The files go to the trash, from where they can be restored. Where the trash would refuse one, MComix asks to delete it permanently instead. It also takes them out of the recent files and asks about their bookmarks. |
| "Delete permanently" (SHIFT+Delete) | As the trash, but the files are deleted for good. Cancel is the default. |

After any removal the book that comes in place of the first removed is selected, so the keys go on from there.

### Select books

"Select books", in the bar's "View options", selects:

- every book on show (CTRL+A)
- books with no pages (an archive of videos, say, added before the library refused such books)
- books whose file is not there: deleted or moved outside MComix, or on a drive not connected

Then move or remove them together.

### Check books for damage

"Select books → Books that cannot be read in full" reads every file of each book on show, a few books at once.
It lists the books that cannot be read:

- damaged, with how many of its files cannot be read (their names are in the row's tooltip)
- encrypted (no password is asked for)
- not an archive at all
- in a format nothing installed here reads

Stop lists what was found so far.
"Select in library" selects them, to move, repair or remove together.
The files are unpacked into the system's temporary folder, or the unpack folder the preferences name.
Each is deleted again as it comes out, and nothing is written in the library.

### Properties

"Properties", or ALT+Return, describes the selected book:

- its file, format and pages
- when it was added and last read
- its collections
- what its ComicInfo.xml, or the ComicBookInfo tags in its ZIP's comment, say

Several books are summed up: how many, their pages and size, how many were started and finished, and their folder where they share one.

## Reading lists

A collection is a reading list once its books are put in order by hand.

1. Choose "Sort", "By hand" in the bar's "View options".
2. Drag a cover onto another: it takes that cover's place.

- Dropped past the last cover, it goes last. Several selected covers move together.
- ALT+Left and ALT+Right, or ALT+KeyPadLeft and ALT+KeyPadRight, move the selected books one place.
- Books nobody has placed follow the placed ones, by path. So does a book added later.
- The order is the collection's own: a book in two collections has a place in each.
- "All books", "Recent", "Bookmarks" and the folders keep no order. Under another sort a drag between covers does nothing.
- Books of a collection under it follow, by path. They are put in order in their own collection.
- Opened from the library, the books are read in that order: the next archive is the next cover.
- "Duplicate" keeps the order.

## Watched folders

"Watched folders…", in the library's bar or in place of the covers while the library is empty, names folders to look in for new books.
Each has its collection and whether subfolders are searched.
Trash folders among the subfolders are passed over.

- "Add…" puts folders on the list: several selected together in the folder dialog are all added.
- "Remove", or Delete, takes the selected folder off the list. Its books stay in the library.
- Under "Excluded folders", "Exclude…" names folders inside the watched ones for the search to pass over, with everything under them. The folder dialog starts in the selected watched folder.
- "Include", or Delete, has the search look there again. Books already added from an excluded folder stay.
- A watched folder inside an excluded one is still searched. Excluding it from the folder above, and watching it into a collection of its own, files its books there alone.
- "Scan now" searches at once. Closing an edited list searches too.
- "Folders" in the list of collections shows each watched folder and the folders inside it that hold books. It follows the books as they are added, moved and removed, and cannot be renamed or filed into.
- A book that has been read, and so is in "Recent" alone, is filed in the folder's collection by the next search. A folder watched into no collection leaves it as it is.

### What a search does

- Once every folder has been searched, one message over the covers says how many books were added from each folder, and names those that could not be added, such as a damaged archive, and the folders that could not be read.
- Later searches pass over those until the file changes or MComix starts again.
- It follows a book moved or renamed within the folder, or moved into it from elsewhere, found by its name and size. The book keeps its collections, cover, bookmarks and the page it was left at.
- It removes a book deleted from the folder.
- While ["Make books smaller…"](free-up-space.md) writes books again, a search waits until it is done.
- Books on a drive not connected are kept.
- With "Make books smaller when they are added to the library" on, the books added are made smaller once every folder has been searched; those moved are not (see [Books added to the library](free-up-space.md#books-added-to-the-library)).
- A watched folder that is not there is left alone, for "Relocate…" to follow.

### Scan when the library opens

With "Look for new books when the library is first shown", the search runs the first time the library is shown after MComix starts.

From then on, the folders are watched too.
A book copied or moved into one is added a moment after it has arrived.
This holds for a new subfolder of one searched with its subfolders.
A book deleted or moved away is followed or removed as the search does.
The first 1000 folders are watched; a deeper library is still searched when it is first shown.

## Recent books

- While "Remember recently opened files" is on, every archive opened joins the "Recent" collection with the page it was left at.
- That page is remembered by its picture, so re-sorting the archive does not move it.
- Turning it off stops this, and offers to clear what is kept.
