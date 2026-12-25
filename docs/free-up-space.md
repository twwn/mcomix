# Free up space

Three commands make books smaller on disk.
They are under "Free up space" in the library's right-click menu, for the selected books, and in the File menu, for the open book (see [Reading](reading.md#free-up-space)).

| Command | What it does | Loses detail |
|---|---|---|
| "Make pages smaller without loss…" | Writes PNG and GIF pages as lossless WebP, optimizes JPEG pages | No |
| "Shrink oversized pages…" | Scales pages taller than a limit down, as WebP | Yes |
| "Repack as ZIP…" | Writes the book again as ZIP, every file as it was | No |

"Find duplicates" is in the same submenu: see [Find duplicates](duplicates.md).

## Make pages smaller without loss…

The command writes the selected books again.
Each PNG or GIF page becomes a lossless WebP, and each JPEG page is optimized without loss.
It does so only where every pixel is kept and the page gets smaller (the same test as in [Saved archives](editing.md#make-pages-smaller-without-loss)).

- Nothing else changes: every other file stays as it was, and so do a ZIP's comments and empty folders.
- A page keeps its name but for the extension.
- No ComicInfo.xml is added, and a CBZ stays a CBZ.
- A ComicInfo.xml that an earlier MComix [left unreadable](editing.md#comicinfoxml) is repaired, here and by the two commands below.
- Bookmarks, page marks and turns, the chosen cover and the page a book was left at follow the renamed pages.
- It is offered where at least one selected book is in a format MComix can write.

### Progress and summary

The command asks first, naming how many books, since a whole library can take hours.
While it runs, it shows:

- the book it is on and how far it is over all of them
- how many books it has stored and the room saved
- after a few seconds, about how long is left

Stop, closing the window or quitting MComix keeps every book already done.
The book being written is left as it was.

A book another program has written in the meantime is left as it was.
Where the book as it was does not go to the trash, the new file is read back first and every file in it checked.
One that does not read back whole replaces nothing.

The summary counts the books left as they were, by reason:

- no PNG, GIF or JPEG pages (as in a book of WebP pages done before)
- no page made smaller (as in a book with JPEG pages done before)
- encrypted, archives inside, or split into volumes
- damaged, or not an archive
- a format MComix does not write, such as PDF, EPUB or LHA (named)
- changed by another program while it was being written (named)
- the program that writes the format not installed (rar for a RAR, 7z for a 7z)
- open in the main window

It names up to ten books that could not be written, one to a line.

"Save log…" writes a text file that lists every book under what became of it:

- stored, or stored without damaged files
- left as it was, and why
- not written, and the error
- not yet looked at

Find the books it left alone there, to repack by hand.

"Collect books with errors" is offered where there are any.
It closes the summary and puts the books that could not be written, were written without damaged files, or could not be read at all into the collection "Books with errors".
The collection is made where there is none.
The library shows it with those books selected, to move or remove them together.

## Shrink oversized pages…

![Shrink oversized pages with four books found](images/mcomix-shrink.avif)

<sub>The pages are from "The Potion of Flight", episode 1 of [Pepper&Carrot](https://www.peppercarrot.com/) by David Revoy, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), scaled down.</sub>

The command makes the pages of the selected books that are taller than a limit as high as the limit, as WebP.
It is for books scanned at far more pixels than any screen shows.
Unlike the command above it loses detail, so it writes nothing before it has listed the books it would change.
It is offered where "Make pages smaller without loss…" is.

### Step 1: the question

It asks first for three values, and keeps them for the next time.

| Value | Begins at | Meaning |
|---|---|---|
| Height limit | 4320 pixels | Twice the height of a 4K screen |
| WebP quality | 90 | Quality of each page written |
| Least saving | 25 percent | The share of a book it has to save to be ticked |

A long strip, far higher than wide, is judged by its width alone.
It is narrowed to two thirds of the limit where it is wider than that, and never cut down by its height.
A spread, wider than high, is judged by its height like any other page.

### Step 2: "Find books"

"Find books" reads each book, with Stop.
It lists the books with a page over the limit, those that save the largest share first, and for each:

- how many such pages it has
- about how much smaller it would be, in size and as a share of the book

The estimate comes from a few of its pages shrunk to try.
A book is ticked where it would save at least the share set.
A book with a few large pages among many small ones is listed unticked.
Say it would go from 40 MiB to 35 MiB: its pages would lose detail for an eighth of its size.
The total to save counts the books ticked.
Books left out are counted by reason, as in the summary above, with one more: no page over the limit.

### Step 3: "Shrink"

"Shrink" writes the books left ticked, with the progress, Stop, summary and log of the command above.

- Each page over the limit becomes a WebP of the same name but for the extension.
- A page that would come out no smaller is left as it was.
- So is an animated page, and one whose colors a WebP would not keep (CMYK, 16 bits a channel, a gamma of its own).
- Every other file stays as it was, and so do a ZIP's comments and empty folders.
- Each book written goes to the trash as it was, from where it can be restored.

## Repack as ZIP…

The command writes the selected books again as ZIP, with every file as it was, and its date.
A page already compressed (JPEG, PNG, WebP, GIF, AVIF) is stored.
Anything else is compressed where that pays.
It asks first.

- It is offered where at least one selected book is an archive of files, which a PDF or an ebook is not.
- A RAR needs no rar program for it.
- A ZIP's comments and its empty folders go along, unless "Keep empty folders and comments when repacking as ZIP" is off (see [Preferences](preferences.md)).
- The comments and empty folders of other formats are dropped.
- The library, bookmarks, page marks and turns, the chosen cover and the page a book was left at follow the book to its new name.
- Progress, Stop, summary and log are those of "Make pages smaller without loss…".
- The summary says how much larger books came out where they did: a 7z can be smaller than the ZIP of the same files.

### A book in another format

A RAR, 7z, tar or LHA book is replaced by the ZIP.

| Old name | New name |
|---|---|
| book.cbr, book.cb7, book.cbt | book.cbz |
| any other | the same name ending in .zip |

The old file is removed, not put in the trash, since the ZIP holds all of it.
The ZIP is read back first and every file in it checked.
A ZIP that does not read back whole leaves the book as it was.
A book is also left as it was where its new name is taken by another file, or where it is reached through a symbolic link.

### A book that is a ZIP already

A ZIP is written again under its own name where that makes it smaller or faster to read.
That is the case for a CBZ whose text was not compressed, and for one whose pages were compressed again or whose files are packed with bzip2, LZMA or Zstandard.
Those are stored or deflated.
Stored, such a book can come out a little larger, and reads back many times faster.
A ZIP packed that way already, as one repacked before, is read through once, to check every file in it.
It is then left as it was.

## Use the commands together

The three commands can be done in one go.
Each question offers the others as ticks:

| Command | Ticks offered | Ticked to begin with where |
|---|---|---|
| "Make pages smaller without loss…" | "Also repack each book as a ZIP" | an edited archive is always saved as a ZIP (see [The format a save is written in](editing.md#the-format-a-save-is-written-in)) |
| "Repack as ZIP…" | "Also make the pages smaller without loss" | PNG pages become WebP when saved (see [Saved archives](editing.md#make-pages-smaller-without-loss)) |
| "Shrink oversized pages…" | "Also make the other pages smaller without loss" and "Also repack each book as a ZIP" | the same as the two above |

A tick counts for that run only, and changes no preference.

Ticked together, the steps are one pass over each book:

- Each page is written once: a page over the limit is shrunk, and any other is made smaller without loss.
- The book is packed as a ZIP last, named as above.
- A book shrunk still goes to the trash as it was, repacked or not.
- A book made smaller without loss and repacked is replaced, as a repack is.
- The room "Shrink" adds up before writing counts the shrink alone, so the books take at most that.

## Damaged books

A book with a file that cannot be read is left as it was.
Written over, it would lose what another tool could still recover from that file.
The summary counts it among the damaged books.

The question asked first has a tick, "Also write books that have damaged files, leaving those files out".
Ticked, it writes such books without those files instead.

- The summary counts such books, and the saved log names each file left out.
- The choice is kept for the next time.
- A full disk or a refused folder fails the book either way.
- "Shrink oversized pages…" has no such tick. It writes the book without the damaged files where the book as it was goes to the trash, and leaves it alone where the original would be deleted permanently.
- For "Repack as ZIP…", the ZIP is written without the damaged files, and the old archive, which still holds what can be got out of it, is removed.

## Books with no trash

Some books have no trash:

- those in a folder bind-mounted from another partition
- those on a tmpfs such as `/tmp`
- those on a mount with the option `x-gvfs-notrash`
- those on a drive whose top folder you may not write to

A folder bind-mounted from another partition, or a tmpfs, gets a trash with the mount option `x-gvfs-trash` in `/etc/fstab`, from GLib 2.82.

"Shrink oversized pages…" says at its start how many there are, before it reads any book, and asks what to do with them.
The choice counts for that run only.

| Choice | Result |
|---|---|
| "Move the originals to a trash folder MComix makes" (picked to begin with) | The originals go to `.Trash-` and your user number, such as `.Trash-1000`, as high on the same drive as you may write. Point at the choice to see where. The summary names it too. |
| "Do not shrink these books" | They are left out, unread. |
| "Delete the originals permanently" | Each book is replaced in place. The list of books found says how many originals will be deleted. |

The trash folder is laid out as other desktop trash folders are, so programs such as trash-cli can list, restore or empty it.
The GNOME trash does not show it.
Deleting the folder frees the room.

## A full disk

The trash keeps the room the books took until it is emptied.
A long run therefore takes more of the disk the further it goes.

- Before writing, "Shrink" adds up what the books ticked will take once shrunk.
- Where a disk has less room free, it asks first.
- "Delete originals permanently" then replaces each book in place instead of trashing the original. Cancel is the default.
- Once a book cannot be written for want of room, the run stops there, and the summary says the disk is full.
- Shrink the books not yet looked at again once the trash is emptied.
