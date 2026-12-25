# Free up space

One command makes books smaller on disk.
It is "Free up space → Make books smaller…" in the library's right-click menu, for the selected books, and "Free up space…" in the File menu, for the open book (see [Reading](reading.md#free-up-space)).
It asks what to do, in any combination:

| Step | What it does | Loses detail |
|---|---|---|
| "Make pages smaller without loss" | Writes PNG and GIF pages as lossless WebP, optimizes JPEG pages | No |
| "Shrink oversized pages" | Scales pages taller than a limit down, as WebP | Yes |
| "Repack as ZIP" | Writes the book as a ZIP, every other file as it was | No |

"Find duplicates" is in the same submenu of the library: see [Find duplicates](duplicates.md).

## The question

![The question, with the page height limit, the WebP quality and the least saving under Shrink oversized pages](images/mcomix-free-up-space.avif)

- The ticks are those of the last time. Only "Shrink oversized pages" is never ticked to begin with, since it loses detail.
- "Make smaller" writes the books. With "Shrink oversized pages" ticked, the button is "Find books", which writes nothing yet: see [Shrink oversized pages](#shrink-oversized-pages).
- The question counts the books that none of the steps ticked can write. A PDF is never written, and a RAR without the rar program only with "Repack as ZIP".
- The command is offered where at least one selected book is an archive of files, which a PDF or an ebook is not.
- "Also write books that have damaged files, leaving those files out" is for [damaged books](#damaged-books).

The steps ticked are one pass over each book:

- Each page is written once: a page over the limit is shrunk, and any other is made smaller without loss.
- The book is packed as a ZIP last.
- Every other file stays as it was, and so do a ZIP's comments and empty folders.
- Bookmarks, page marks and turns, the chosen cover and the page a book was left at follow the book and its pages to their new names.
- No ComicInfo.xml is added. One that an earlier MComix [left unreadable](editing.md#comicinfoxml) is repaired.

## Progress and summary

A whole library can take hours.
While the books are written, the window shows:

- the book it is on and how far it is over all of them
- how many books it has written and the room saved
- after a few seconds, about how long is left

Stop, closing the window or quitting MComix keeps every book already done.
The book being written is left as it was.

A book another program has written in the meantime is left as it was.
Where the book as it was does not go to the trash, the new file is read back first and every file in it checked.
One that does not read back whole replaces nothing.

The summary says how much smaller the books are together, or how much larger: a 7z can be smaller than the ZIP of the same files.
It counts the books left as they were, by reason:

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

- written again, or stored without damaged files
- left as it was, and why
- not written, and the error
- not yet looked at

Find the books it left alone there, to repack by hand.

"Collect books with errors" is offered where there are any.
It closes the summary and puts the books that could not be written, were written without damaged files, or could not be read at all into the collection "Books with errors".
The collection is made where there is none.
The library shows it with those books selected, to move or remove them together.

## Make pages smaller without loss

Each PNG or GIF page becomes a lossless WebP, and each JPEG page is optimized without loss.
That is done only where every pixel is kept and the page gets smaller (the same test as in [Saved archives](editing.md#make-pages-smaller-without-loss)).

- A page keeps its name but for the extension.
- A book keeps its format, unless it is repacked too.
- Some other comic readers cannot show WebP.

## Shrink oversized pages

Pages taller than a limit are made as high as the limit, as WebP.
This is for books scanned at far more pixels than any screen shows.
It loses detail, so nothing is written before the books it would change are listed.

### The limit

Ticked, it asks for three values, and keeps them for the next time.

| Value | Begins at | Meaning |
|---|---|---|
| Page height limit | 4320 pixels | Twice the height of a 4K screen |
| WebP quality | 90 | Quality of each page written |
| Least saving | 25 percent | The share of a book it has to save to be ticked |

A long strip, far higher than wide, is judged by its width alone.
It is narrowed to two thirds of the limit where it is wider than that, and never cut down by its height.
A spread, wider than high, is judged by its height like any other page.

### "Find books"

"Find books" reads each book, with Stop.
It lists the books with a page over the limit, those that save the largest share first, and for each:

- how many such pages it has
- about how much smaller it would be, in size and as a share of the book

The estimate comes from a few of its pages shrunk to try.
A book is ticked where it would save at least the share set.
A book with a few large pages among many small ones is listed unticked.
Say it would go from 40 MiB to 35 MiB: its pages would lose detail for an eighth of its size.
The total to save counts the books ticked.

"Make smaller" then writes the books:

- Those left ticked are shrunk, and get the other steps ticked.
- All others that were read get only the other steps. The window says how many they are.
- Without another step ticked, the others are left as they were, and counted by reason.
- After Stop, the books not read are left alone.

### What becomes of a book shrunk

- Each page over the limit becomes a WebP of the same name but for the extension.
- A page that would come out no smaller is left as it was.
- So is an animated page, and one whose colors a WebP would not keep (CMYK, 16 bits a channel, a gamma of its own).
- The book goes to the trash as it was, repacked or not, from where it can be restored.

### Books with no trash

Some books have no trash:

- those in a folder bind-mounted from another partition
- those on a tmpfs such as `/tmp`
- those on a mount with the option `x-gvfs-notrash`
- those on a drive whose top folder you may not write to

A folder bind-mounted from another partition, or a tmpfs, gets a trash with the mount option `x-gvfs-trash` in `/etc/fstab`, from GLib 2.82.

With "Shrink oversized pages" ticked, the question says how many there are, before any book is read, and asks what to do with them.
The choice counts for that run only.

| Choice | Result |
|---|---|
| "Move the originals to a trash folder MComix makes" (picked to begin with) | The originals go to `.Trash-` and your user number, such as `.Trash-1000`, as high on the same drive as you may write. Point at the choice to see where. The summary names it too. |
| "Do not shrink these books" | They are not read, and get only the other steps ticked. |
| "Delete the originals permanently" | Each book is replaced in place. The list of books found says how many originals will be deleted. |

The trash folder is laid out as other desktop trash folders are, so programs such as trash-cli can list, restore or empty it.
The GNOME trash does not show it.
Deleting the folder frees the room.

### A full disk

The trash keeps the room the books took until it is emptied.
A long run therefore takes more of the disk the further it goes.

- Before writing, MComix adds up what the books ticked will take once shrunk.
- Where a disk has less room free, it asks first.
- "Delete originals permanently" then replaces each book in place instead of trashing the original. Cancel is the default.
- Once a book cannot be written for want of room, the run stops there, and the summary says the disk is full.
- Shrink the books not yet looked at again once the trash is emptied.

## Repack as ZIP

The book is written again as a ZIP, with every file as it was, and its date.
A page already compressed (JPEG, PNG, WebP, GIF, AVIF) is stored.
Anything else is compressed where that pays.

- A RAR needs no rar program for it.
- A ZIP's comments and its empty folders go along, unless "Keep empty folders and comments when repacking as ZIP" is off (see [Preferences](preferences.md)).
- The comments and empty folders of other formats are dropped.

### A book in another format

A RAR, 7z, tar or LHA book is replaced by the ZIP.

| Old name | New name |
|---|---|
| book.cbr, book.cb7, book.cbt | book.cbz |
| any other | the same name ending in .zip |

The old file is removed, not put in the trash, since the ZIP holds all of it. Only a book shrunk goes to the trash.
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

## Damaged books

A book with a file that cannot be read is left as it was.
Written over, it would lose what another tool could still recover from that file.
The summary counts it among the damaged books.

With "Also write books that have damaged files, leaving those files out" ticked, such books are written without those files instead.

- That holds for each step, the shrink included.
- The summary counts such books, and the saved log names each file left out.
- Only a book shrunk goes to the trash as it was. Otherwise the old archive, which still holds what can be got out of the file, is written over or removed.
- A full disk or a refused folder fails the book either way.

## Books added to the library

With "Make books smaller when they are added to the library" on (see [Preferences](preferences.md#behavior-tab)), each archive new to the library is made smaller without the question.
That holds for books added by hand, dropped on the library or found in a [watched folder](library.md#watched-folders).

- The steps, the values and the tick for damaged books are the ones kept from the question. They are in Preferences too, above the option, and changing them in either place changes both.
- "Shrink oversized pages" is not kept from the question, so it has an option of its own: "Shrink the oversized pages of those books too".
- A book is then shrunk only where that saves at least the share set and the trash takes the original. Otherwise it gets only the other steps.
- A book the library holds already is left as it was. So is one that only moved to another folder, found by its name and size. Renamed outside MComix, it counts as new.
- A book opened but never added, and so in "Recent" alone, counts as new once it is added.
- The books of one search, from every watched folder, are done in one go. The window shows the progress, and Stop leaves the rest as they were.
- The window closes by itself, and a message over the covers says what was saved. It stays, with its summary, where a book was found at fault or the disk is full.
- Books that were in the library before the option was turned on are not touched.
