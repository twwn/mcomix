# Editing books

MComix edits the open book: rename, reorder, swap and delete pages, with undo.
The archive on disk is untouched until the changes are written.

## In the main window

- "Copy page", under "Page" in the right-click menu, copies that page as an image and as its file's path.
- "Edit → Copy", or CTRL+C, copies the view: both pages, joined, in double page mode.
- "Save page as…", under "Page" in the right-click menu and the File menu, saves that page to a file of its own.
- "File → Print…" opens a Print window with a preview of the first sheet and the number of sheets.
  - Its "Print…" button opens the desktop's print dialog for printer, paper and copies. The choices are kept for the next print.
  - What: the view as shown, as "Edit → Copy" copies it; the current page; or a range of the book's pages.
  - On each sheet: one page, two facing pages in the reading direction, or the spread as double page mode shows it.
  - Size: the whole page, as large as it fits; filling the width; or the page's actual size.
  - The first sheet is turned the way its picture is; a sheet shaped the other way, such as a wide spread among tall pages, is turned the other way from it.
- A thumbnail dragged from the sidebar to a file manager copies that page's file there.
- "Rename page…", in the page's menu or F2, names the page for the next save.
  - The name replaces the whole old one; the entry picks out everything but the extension.
  - A name without an extension keeps the old extension.
  - On Windows, a character Windows refuses in a file name (`: * ? " < > |`) becomes `_`, as in the names of an opened archive.
  - Renaming can change the book's order next time it opens, since an archive is ordered by name.
  - In a folder of images the file is renamed at once; a name a file that is not a page already has is refused.
  - A name another page holds is flagged in the dialog, with two choices: "Swap the names", which gives that page this page's old name, and "Replace", which gives this page the name and takes the other page out of the book.
  - In a folder of images "Replace" writes over its file.
- "Save rotation to file", in the page's menu, turns a JPEG picture in its file as the page is shown turned by hand, without loss, and the page then shows upright by itself in any viewer.
  - Where the picture's size lets them, its compressed blocks are turned with `jpegtran` ([Install](install.md#requirements); the Windows packages and the Flatpak bring it).
  - Otherwise only its Exif orientation tag is turned. With "Automatically rotate images according to their metadata" off MComix would not show that turn, so it refuses and says why.
  - In a folder of images the file is written at once. In an archive the page is turned for the next save, and "Edit → Undo" gives back the page and its turn.
  - Not offered for other formats, in an archive MComix cannot write, with "Keep transformation" on, or in continuous mode.
- CTRL+SHIFT and a click, on a page or its thumbnail, marks that page, drawn with a dashed outline; the next such click swaps the two.
  - Clicking the marked page again unmarks it.
  - The mark stays on its picture when other pages are taken out, put back or reordered, and goes with it when it is taken out.
  - The same keys drag one page onto the other, in double page mode or among the thumbnails.
- "Delete page", in the page's menu, removes that page; "Edit → Undo" puts it back.
- CTRL and a click, on a page or its thumbnail, picks that page out (outlined in red, in the thumbnails too); again puts it back.
  - Escape, or "Put back pages picked out" in the Edit menu and under "Page" in the right-click menu, puts back all of them.
  - Delete removes every page picked out at once; "Edit → Undo" puts them back.

## The archive editor

![The archive editor with three pages selected](images/mcomix-edit-archive.avif)

<sub>The pages are from "The Potion of Flight", episode 1 of [Pepper&Carrot](https://www.peppercarrot.com/) by David Revoy, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), scaled down.</sub>

"Edit → Edit archive" or CTRL+E opens it on the book: an archive or a folder of images.
It opens at the page on screen, or at the first page picked out.
CTRL+E again closes it, as "Close" does, and keeps its changes.

### Pages and comment files

- "Pages" shows the pages as thumbnails, each with its page number and file name under it. A long name is cut in the middle, keeping its end; the whole name is in the tooltip.
- "Comment files" lists the text files that came with them: those whose names end in one of the comment file endings in the preferences, .txt, .nfo and .xml unless changed. A ComicInfo.xml is one of them, and so is kept when the book is saved.

### Reorder pages

- Drag pages into another order. With several selected, a drag from one of them moves them all, in their order. Hold a dragged page near the top or bottom edge to scroll.
- The keyboard moves the selected pages as it moves covers in the library:
  - ALT+HOME and ALT+END: to the first or last place.
  - ALT+LEFT and ALT+RIGHT: one place earlier or later in the book.
  - ALT+UP and ALT+DOWN: one row of thumbnails up or down, as many places as a row holds.
- CTRL with the arrows moves the focus and leaves the selection as it is; CTRL+SPACE adds the focused page to it or takes it out. So pages far apart can be gathered before a move.

### Add, remove and rename
- "Remove pages" or "Remove files", in the lists' right-click menus, or Delete, takes out what is selected; the page that takes the place of the first one removed is selected next. Pages added, by Import, Paste, a drop or an undo, are selected and scrolled to.
- "Rename page…" or F2 names the selected page, pasted or dropped in pages too; "Rename file…" or F2 names a comment file, when it is the only one picked out.
- "Save page as…" in the page's right-click menu saves a copy of the selected page to a file of its own.
- "Import…" adds images and comment files from disk, the images after the last page selected, as Paste does, or at the end. A file that is neither is left out, and the page says how many were. It is also in the page grid's right-click menu.
- A page dragged out of "Pages" is copied to where it is dropped: another MComix's archive editor, or a file manager. With several pages selected, a drag from one of them takes them all.
- Hold Shift as you drop to move the pages instead: they leave this book, and Undo puts them back.
- "Copy pages" (CTRL+C), in the page's right-click menu, puts the selected pages on the clipboard as files.
- "Paste" (CTRL+V) adds what the clipboard holds after the last page selected, or at the end: pages copied in another MComix, files copied in a file manager, or a picture, such as one "Copy page" copied.
- Pictures dropped on "Pages", from another MComix or a file manager, go in before the page they are dropped on; one undo takes them out again. MComix keeps its own copies of them until the book closes.
### Undo

- "Undo" in the editor's row takes back the last change at one click, as CTRL+Z does.
- The arrow beside it holds "Undo all" and "Redo" (CTRL+Y or CTRL+SHIFT+Z). The two lists' right-click menus have all three.
- In a window too narrow for the whole row, the arrow also holds what the row has no room for: "Import…" first, then "Save as…", then "Close". "Undo" and "Save" stay in the row.
- "Undo all" takes back every change to the book that can be undone; Redo makes them again. Where changes made before the editor opened, in the main window or in the editor open before, would go too, it asks first and says how many there are.
- Undo and "Undo all" are grayed while there is nothing to take back, Redo while nothing taken back can be made again, here and in the main window's Edit menu.

### Save and leave

- A change made in the editor is a change to the book, as one made in the main window is: nothing is written until it is saved, and leaving the book offers to write it.
- Undo in the main window takes it back; "Edit → Undo all" takes back every change to the pages at once.
- After a reordering or a removal the main window stays on the page it showed, at its new place, or on the page after it where that page was removed. The pages picked out there stay picked out.
- "Save", at the end of the row, writes the changes over the book's own archive, as "File → Save" does; it is grayed while there is nothing to write.
- "Save as…" writes pages and comment files as a new archive, and says on the page where it went. The book it was made from stays, except under "Always a ZIP" (below).
  - Saved over the book itself, it is what the main window shows from then on, with no page picked out, and a change the window had not written is not offered again.
- "Close" and Escape leave the editor without a question: nothing is written, and the book keeps the changes made in it.
- A double-click on a page, with the left button and no CTRL, SHIFT or ALT held, shows that page in the main window and leaves the editor as "Close" does. Enter, with no CTRL, SHIFT or ALT held, does the same to the page with the keyboard focus. A drag from a page leaves the editor where it is.
- The editor closes with its book. A book holding changes that no archive holds is asked about first:
  - a ZIP, with the offer to write it (see [Writing the changes](#writing-the-changes));
  - a book that cannot be written back, such as a folder, a PDF or, by default, a RAR or 7z, with "Close the book with changes that are not saved?": "Go on editing" keeps the book open and "Close the book" lets it go with its changes. It is not asked about once its pages are as they were opened, or as "Save as" last wrote them.

### The main window meanwhile

- What would act on the page under the editor waits, in the menus and by its key: turning, scrolling, rotating and flipping it, Back and Forward, its right-click menu, "Copy", "Save page as…", "Print…", "Delete", "Move to", the lens, zoom and "Invert image colors".
- So does "Rename archive…", which would rename the archive under the editor's changes. "Free up space…", which would rewrite it, is left out of "File".
- The book's "Properties", comments, "Open with" and "Open containing folder" stay, and the window's other keys work as usual, such as F11 or CTRL+Q.
- "Edit → Undo", "Undo all" and "Redo" act on the editor's changes; "Undo all" asks first as the editor's does.
- The editor's keys for undoing, renaming (F2), removing (Delete), copying (CTRL+C) and saving a page (CTRL+SHIFT+S) are the main window's keys for "Undo", "Redo", "Rename page", "Delete", "Copy" and "Save page as", as the Shortcuts tab names them. A key given one of those in Preferences works in the editor too, and the editor's menus show it.

## Writing the changes

- "File → Save" (CTRL+S) writes the changes to the archive at any time. It is grayed while there is nothing to write, or the book cannot be written back.
- While a change is not written, the window title starts with an asterisk.
- MComix offers to write the archive after any change made to the pages in the main window, and when a book with pages picked out is left.
- A change not yet written, one made in the archive editor too, is offered on the way out: closing the book, opening another (also by turning past the last page), and quitting.
- For a book that can be written back, that question offers "Save" (Enter), "Close without saving", and "Go on editing", which keeps the book open with its changes; Escape and closing the question do the same.
- Each offer can be answered for good. The question on the way out has an answer of its own, so "Not now" for good after a change still asks before a change is lost. Take either back under "Prompts answered for good" in the preferences.
- Nothing is asked when every change was undone, when the book was saved after its last change, or when MComix deleted the archive.
- An archive another program has written since the book was opened is not written over unasked: what that program changed would be lost. "Cancel" leaves it as it is, and on the way out keeps the book open.
- A save that takes more than half a second shows its progress. "Cancel" leaves the archive on disk as it was and the changes to be written later; on the way out it also keeps the book open.
- A save that fails, as on a full disk, says so and leaves the changes to be written later; on the way out it also keeps the book open, and the next close asks even where the question was answered for good.
- A book closed or opened during a save waits for it.
- Deleting the open file takes it out of the recent files and the library. Bookmarks in it are asked about first.
- A RAR book in volumes is deleted, moved or renamed whole: name.part1.rar and every volume after it. A new name keeps the numbering: "New" renames the set New.part1.rar, New.part2.rar, …
- Once the file is gone, the next one in its folder opens, or the last one. A file that could not be deleted stays open, on the same page.

## Saved archives

Each save writes every page again, named after the book.

### Page names

- Pages are numbered in reading order: a twelve-page "Batman 01.cbz" is written "01 - Batman 01.jpg" to "12 - Batman 01.jpg".
- Numbers take as many digits as the page count needs: a three-page book counts "1" to "3".
- The old page names are not kept, so a reordered book's names say its new order.
- Comment files keep their names; one a page has taken gets an underscore in front.
- The ComicInfo.xml MComix writes keeps its own name.
- In a CBZ, a page that is compressed already (JPEG, PNG, WebP) is stored as it is.
  Compressing it again saves a tenth of a percent and slows the book down.
- Text files and uncompressed pictures, such as BMP, are compressed.

### Make pages smaller without loss

With "Make pages smaller without loss when saving an archive", each PNG or GIF page is written as a WebP, its name ending in .webp: "03 - Batman 01.webp".
The same test as for [Free up space](free-up-space.md#make-pages-smaller-without-loss) applies: a page changes only where every pixel is kept and the page gets smaller.

Page | Written as
-----|-----------
PNG or GIF | A WebP, where it decodes to exactly the same pixels and is smaller. Drawn and painted pages took a quarter to three fifths less room.
PNG that WebP cannot hold exactly | Stays a PNG: 16 bits a channel, wider or higher than 16383 pixels, or a gamma other than sRGB's.
Animated PNG or GIF | An animated WebP, where every frame keeps its pixels and its time, and the loop count is the same. A GIF without a count plays once.
Animated PNG that does not fit | Stays a PNG: its own picture is not a frame, or its frames would need over a sixteenth of the memory at once.
JPEG | Stays a JPEG, with its Huffman tables optimized by `jpegtran` where that is smaller. Pixels, Exif and name stay.
Other formats | Left as they are.

- A color profile and Exif go along with a page.
  The color under a wholly transparent pixel, which nothing shows, is not kept.
- A GIF's comment is not carried over.
- Most JPEGs from cameras and editors are optimized already; scans written with standard tables shrink by a few percent.
- The pages are converted on all processors at once, as far as memory allows, and the save's progress counts them.
- Some other comic readers and older devices cannot show WebP.

### Keep the original dates

With "Keep the original dates when saving an archive", the saved file gets the modification and access dates of the archive it was made from, instead of the time of saving.

- This also holds for "Save as" in the archive editor and for the library's commands that write books again.
- A book made from a folder of images has no original archive, and gets the time of saving.
- The date a file was created is not kept.
- Backup and sync programs that look only at a file's size and date may miss a book saved this way.
  Other programs may go on showing its old thumbnail.

## The format a save is written in

"Save an edited archive as" in [Preferences](preferences.md) sets the format.

"Save an edited archive as" | A book other than a ZIP is saved as
----------------------------|-------------------------------------
"A ZIP, where it is one; others through Save as" (the default) | A new file through "Save as". Only a ZIP is written over itself.
"The format it was opened in" | Its own format where MComix can: ZIP and tar always, 7z with the `7z` program, RAR with `rar`. `unrar` cannot write RAR, and a PDF is never written; those are saved as a ZIP.
"Always a ZIP, replacing other formats" | A ZIP that takes its place.

Only the last two write a book other than a ZIP over its own file.
Under any of them, a RAR in volumes is saved as a new file through "Save as".

### Always a ZIP

A RAR, 7z, tar or LHA book is written as a ZIP when its changes are saved: Book.cbr, Book.cb7 or Book.cbt becomes Book.cbz, and any other name ends in .zip.

- The ZIP is read back first, every file in it checked.
  One that does not read back whole is dropped, and the book is left as it was.
- Otherwise the old file is removed and a notice says "Saved as" the new name.
- The book is then read from the ZIP, at the same page; the library, bookmarks and the page it was left at follow it.
- A book whose new name another file holds is not saved, and MComix says so.
- A book reached through a symbolic link is saved as before.

### Save as in the archive editor

- "Save as" writes a ZIP and offers the name it takes as one: a ZIP keeps its own name, Book.cbr is offered as Book.cbz, Book.rar as Book.zip.
- Saved under that name, where no file has it, the ZIP replaces the book, as a save from the window does.
- Under any other name the book stays.
- "Repack as ZIP" under "Free up space" does the same for books without changes: see [Repack as ZIP](free-up-space.md#repack-as-zip).

## ComicInfo.xml

- Every archive MComix saves carries a ComicInfo.xml, the metadata file comic readers agree on.
- MComix writes two fields: PageCount and Pages, the number of pages and the size of each, so other readers can lay the book out before decoding it. Pages marks the first page as the front cover.
- An archive's existing ComicInfo.xml keeps every other field. In Pages, what it says about a page, such as the chapter that starts there, stays with that page when others are deleted, added or moved.
- MComix 26.12.1 and earlier could leave one no program can read, with xmlns:xsi declared twice. MComix reads it, and repairs it when the book is next saved or [made smaller](free-up-space.md).
