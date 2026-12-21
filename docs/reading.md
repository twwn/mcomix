# Reading

![MComix' main window](images/mcomix-mainwindow.png)

<sub>Shown: "The Potion of Flight", episode 1 of [Pepper&Carrot](https://www.peppercarrot.com/) by David Revoy, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), scaled down.</sub>

This page covers the window, opening books, moving through them, and how pages are shown.
[Keyboard and mouse](shortcuts.md) lists every binding.

## The window

The menu bar and toolbar are at the top, page thumbnails on the left, the page in the middle and the status bar at the bottom.

- In a narrow window the toolbar leaves out its least used buttons, the magnifying lens first.
  - Previous book and Next book go together, and so do First page and Last page.
  - Buttons greyed for as long as the library or the archive editor is shown, or the pages are read as a strip, go before the others.
- Previous page and Next page always stay, and every button is also in the menu bar and the page's right-click menu.

### Bars

- "View → Bars" shows or hides each bar: "Menubar", "Toolbar", "Statusbar", "Scrollbars" and "Thumbnails". A right click on the menu bar or the toolbar opens the same items.
- "Hide all", in the same menu, the I key or CTRL+M, puts them all away at once; the same again brings back each bar whose own item is ticked.
  - With the menu bar, toolbar and status bar each unticked and no thumbnails shown, it ticks those three instead.
  - Over the library's covers, where I is search text, CTRL+M does it.
  - Meanwhile each bar's item keeps its own tick, so the menu shows which bars come back.
  - Choosing a bar while they are away changes its tick and ends "Hide all".
- The window's title names the book, then the page: "Book.cbz – 12 / 200", ending in "– Slideshow" while one runs.
- "View → Page information" (Tab) lays the file's name, its number among the folder's books and the pages on screen over the page for a moment, in fullscreen too.

### Status bar

- "View → Bars → Statusbar fields" picks the fields it shows: page number, book number in folder, page size and scale, book name, page file name, page file size and date modified.
- Hovering over a field names it. The fields keep their place from page to page.
- In a narrow window the names are cut short in the middle. Where they would keep fewer than about 20 characters, whole fields are left out first: the date, then the page file size, the page file name and the book number.
- A double page's page stretched to the other's size has ", stretched" after its scale.
- The date is the picture's own, as the archive records it. A PDF or MOBI book records none, and shows the file's date.
- Right-clicking the status bar picks the fields too, and copies the page's file name or the book's path: the archive's, or the folder's for a folder of pictures. Not while the library or the archive editor covers the pages.

### Fullscreen

- The F key enters fullscreen. It hides the bars too while "Automatically hide all bars in fullscreen" is set; there "Hide all", the I key or CTRL+M shows them again, or puts them away, until fullscreen is left.
- Escape leaves fullscreen. So does "Leave fullscreen" at the top of the right-click menu.
- Moving the mouse in fullscreen, over the pages or the library's covers, shows a button in the upper right corner that leaves it.
- The button goes again with the pointer when the mouse rests, after "Hide the pointer after" in [Preferences](preferences.md#appearance-tab).
- Where "Flip pages with a left click" is off, a double click on the page enters or leaves fullscreen.

### Scrolling and the lens

- The arrow keys scroll the page. PageDown and PageUp turn it.
- Space and the mouse wheel scroll in a comic page's reading order: sideways, down, sideways again, then to the next page.
- With "Use smart scrolling" off in the [preferences](preferences.md#navigation-tab), they scroll straight down, then turn the page.
  - A page that cannot scroll sideways, as in "Fit width mode", scrolls down only.
  - Two pages side by side that scroll down only are read one after the other: the second from its top once the first is at its bottom.
  - A wide page shown alone in double page mode counts as two.
- L, or the middle mouse button, shows a magnifying lens.

### The right-click menu

- It leads with "Page", what can be done to the page it was opened on; in fullscreen "Leave fullscreen" comes first.
- The menu and that submenu leave out what cannot be done there.
- "Delete page" stands apart, below the rest.
- "Skip this page" passes an advertisement or a blank page over when the pages are turned. The book is not changed; the page keeps its thumbnail, drawn faint. Untick it to read the page again.
- "Cover in the library" makes the page the book's cover in the [library](library.md), for a book the library holds.
- Over an animated page, "Animation" follows: Pause or resume (P), Faster (]) and Slower ([).
- Right-clicking a thumbnail in the sidebar opens the menu for its page.

## Go to a page

- "Go → Go to page…" (G) lists the chapters a book names, or where it names none the folders its pages lie in, and goes to the one picked.
- Typing in the list finds a chapter by any part of its title.
- An EPUB names its chapters in its table of contents, a PDF in its outline, a ComicInfo.xml by the bookmarks of its pages.
- A book that names none lists the folders its pages lie in: each run of pages in one folder is a chapter, titled by the folder's path below the folders all the pages share. A book in one folder, or with fewer than two such chapters, has no list.
- "Go → Back" (CTRL+[) returns to the page a jump left.
- "Go → Forward" (CTRL+]) goes there again.
- "Go → Random page" turns to a page picked at random, never the one on screen.
- Jumps are Home, End, Go to page, a thumbnail, a bookmark and a random page. Page turns are not remembered.
- Both forget their pages when another book opens.

## The open book's file

The File menu and the right-click menu act on the file being read.

### Properties and folder

![The Archive tab of the Properties window](images/mcomix-properties.avif)

<sub>Shown: the same episode of Pepper&Carrot.</sub>

- "Properties" describes the page and its archive.
- It lists series, volume, issue, title, year, writer, artist, publisher, genre, tags, characters, age rating and summary from a ComicInfo.xml, or from the ComicBookInfo tags ComicTagger writes into a ZIP's comment.
- For a file opened through a symbolic link, "Link target" names the file it leads to.
- "File → Comments" (C) shows the archive's text files, such as an info.txt, one tab each; it is greyed for a book without any. Left open as another book opens, it shows that book's, or says it has none.
- "File → Open containing folder" shows the open file in the file manager.

### Move to

"File → Move to" moves the open file or archive to another folder.

- The folder it is in is not offered, and "Other folder…" picked moves nothing.
- Its place in the library, last page, bookmarks and recent-files entry follow it.
- So do the turns and marks given to its pages.
- Changes to its pages not yet written are offered to be saved first, as when it closes.
- Moving to another disk needs room for the whole book first.
- Such a move copies the book. One that takes more than half a second shows its progress, and "Cancel" leaves the book where it was.

Where a file of that name is there already, the message offers "Rename" and "Replace".

- "Rename" asks for a new name, starting with a free numbered one such as "Book (1).cbz".
- Typing a name a file holds offers "Replace" there too.
- "Replace" writes over the file.

### Rename archive

"File → Rename archive…" (SHIFT+F2) renames the open archive in its folder.

- It goes on at the same page, and what follows a moved book follows a renamed one.
- A name typed without an extension keeps the old one.
- A name another file holds is refused.

### Free up space

"File → Free up space" has the three commands of [Free up space](free-up-space.md), done to the open archive.

Command | Offered for
--------|------------
"Make pages smaller without loss…" | An archive MComix can write back in its own format that has PNG or GIF pages, or JPEG pages where jpegtran is installed
"Shrink oversized pages…" | An archive MComix can write back
"Repack as ZIP…" | Any archive of files, a RAR or 7z too, which becomes a .cbz

- None is offered for a book opened with a password or split into volumes.
- A command not offered is left out of the menu, and the whole submenu where none is. It is left out too while the library or the archive editor has the pages' place.
- The three can be done in one go, through the ticks in their questions, as in the library.
- Changes to the book's pages not yet written are offered to be saved first.
- The book is then opened again at the page being read.
- Its bookmarks, marks and turns follow the renamed pages.

## Opening books

CTRL+O opens the [file chooser](file-chooser.md).
Dropping files on the page opens them too.

### What opens

- An archive, PDF, DjVu, EPUB, AZW3 or KFX file opens as one book.
- RAR, 7z, LHA, PDF and DjVu need a helper: see [Install](install.md#requirements).
- An image opens with every image in its folder; a folder opens its images.
- A folder with no images opens its first archive.
- Several files picked at once open as one book of just those.
- A picture whose name has no extension counts as an image: MComix reads what the file holds.
- One with an extension it does not read is left out.
- With "Open a folder with the folders in it as one book" in the [preferences](preferences.md), a folder opens with the images of the folders in it as well.
  - Its own files come first, then those of each folder in it, in natural order, two levels down: `Series/Volume/Chapter` opened at `Series` is one book.
  - Hidden folders and linked folders are left out.
  - The next directory is then the one beside the folder, not one in it.
- The title names each page from that folder down.
- "Reopen the last book read" and "Quit and resume later" bring back that folder again. A bookmark opens the folder its page is in.

### TIFF

- A TIFF of several pages, as a scanner saves a document, opens as a book of them when it is the file opened.
- A page whose dots are not square, as a fax's in standard resolution, is shown in its true shape.
- Next and Previous book do not go from one such TIFF to the next: a folder's TIFFs are its images.

### Kindle books

- A KFX book shows its pages in the book's reading order, each at the largest size the book holds its picture in.
- A picture stored in tiles is put back together.
- One in JPEG XR is shown where `JxrDecApp` is installed (see [Install](install.md#requirements)).
- Pages that are pages of an embedded PDF, as in print replicas, are rendered as a PDF is, where PyMuPDF or MuPDF is installed.
- A book with DRM does not open.
- A book kept in several files, as a Kindle or the Kindle apps keep one, opens from any of them.
- The others are found beside it, or in the `.sdr` folder named after the main one.
- A folder of such parts lists the book once, as the part with its pages. So does a watched folder in the library, and so does a KFX-ZIP, which Calibre's KFX Input plugin gathers such files into.
- A KFX book that reads right to left opens in manga mode.
- "File → Properties" gives its title, year, authors and publisher, as it lists a ComicInfo.xml.

### EPUB

- An EPUB shows the pictures of its pages in the order of its spine, whatever they are called.
- That suits a comic or manga made into an EPUB, fixed-layout from a store or converted from a CBZ.
- A chapter of text alone is no page, and an EPUB of text alone has none.
- A book with DRM does not open.
- An EPUB whose pages turn from right to left opens in manga mode.
- "File → Properties" gives its title, year, authors and publisher, as for KFX.

### Passwords and volumes

- An encrypted archive asks for its password.
- MComix keeps it in memory until it closes, so reopening the book does not ask again.
- It is never written to disk, and forgotten when a page will not unpack with it.
- A RAR book in volumes (name.part1.rar, name.part2.rar, …) is read from its first volume.
- Opening any other volume opens the whole book from name.part1.rar, if it is there.

### Next and previous book

- CTRL+SHIFT+N and CTRL+SHIFT+P open the next and previous archive in the folder.
- Past its last archive they go on into the next folder, as "Go on into the next folder" in the [preferences](preferences.md) describes, while that is on.
  - Past the last book in the directory they open the next directory with a book; past the first, the previous one.
  - The walk stays on the shelf: the directory above the one the book was opened from by hand.
  - It visits the shelf's directories and the ones in those, each before the ones in it, in natural order.
  - It skips directories with no book and does not go into a linked directory.
  - Archives follow an archive and loose pictures follow pictures; a directory with none of that kind opens its other kind.
- For a book opened from the [library](library.md), CTRL+SHIFT+N and CTRL+SHIFT+P open the next and previous of the books it shows, and stop at the last.
- "Go → Books in library order" (CTRL+SHIFT+L) switches them between the library's books and the book's folder in natural order, as after CTRL+Enter in the library. The book and its page stay.
- CTRL+N and CTRL+P open the next and previous folder with a book, the same way.
- "Go → Random book" opens an archive of the folder picked at random, never the open one. It has no key until you give it one, nor has Random page.

### Shuffle

With "Go → Shuffle books" on, CTRL+SHIFT+N and CTRL+SHIFT+P open the folder's archives, or the books the library shows, in random order.
Page turns past either end of a book do too.

- Next picks one not opened yet in this round.
- Previous goes back through the ones opened, and past the first picks one too.
- Once every archive has had its turn, a new round starts.
- The folder is not left, unless it holds no other archive.

### Reload and kept pages

- CTRL+R or CTRL+SHIFT+R reloads the book.
- If its file has been deleted, the next one in its folder opens instead, or the last one.
- The unpacked pages of the two books closed last are kept until MComix closes, so going back to one does not unpack it again.
- They are dropped sooner where they would take more than half the free room in the folder books are unpacked in.
- They are not kept for a book whose pages were changed or handed to an outside program.

## Fit modes

Mode | Key | What it does
-----|-----|-------------
Best fit mode | B | Scales a page down to fit the window.
Fit width mode | W | Scales a page down to the window's width; a taller page scrolls up and down.
Fit height mode | H | Scales a page down to the window's height; a wider page scrolls sideways.
Fit size mode | S | Scales pages to the sizes set in the preferences: one for wide pages such as spreads, one for the rest. By default 3790x960 and 1450x1800.
Manual zoom mode | A | No scaling.

No mode scales a small page up unless "View → Stretch small images" is on.

"View → Crop borders" (O) cuts the plain paper around the drawing off each page, so the drawing fills more of the window.

- Dust and specks on that paper are cut with it.
- So are a scanner's dark edges, the paper's own edge and a spine's shadow, up to a tenth of the page in from its edge.
- A drawing that only shades off into the paper, as a gradient does, keeps that side whole.
- So does a page that would lose more than half its width or height.
- Animated pages are not cropped.
- The lens shows the cropped page; copying and saving a page take it whole.
- The status bar gives the picture's own size, at the scale the cropped page is drawn at.

On a screen scaled above 100 per cent, such as 200 or 150 per cent, pages, the magnifying lens, the thumbnails of the sidebar and the archive editor, and the library's covers are made with the screen's own pixels, so they stay sharp.

### Zoom

- Zooming with the keys or the menu, or resizing the window, keeps the middle of the view on the same part of the page.
- CTRL and the mouse wheel zoom about the pointer: the part of the page under it stays under it.
- Two fingers spread apart or pinched together on a touchpad or a touch screen zoom in the same steps; in continuous mode they widen or narrow the strip.
- Four steps double the page; "Zoom steps to double the size" in the [preferences](preferences.md) sets how many.
- The zoom holds for every book and is kept for the next start. Choosing a fit mode or "Normal size" (CTRL+0) puts it back.

## Double page and manga mode

![Two pages side by side in manga mode, with the thumbnail bar](images/mcomix-double-manga.avif)

<sub>Shown: the same episode of Pepper&Carrot.</sub>

- Double page mode, the D key, shows two pages side by side, so a spread reads as one.
- The cover and pages wider than tall are shown alone, unless the preferences say otherwise.
- "View → Title page alone" turns the cover's half of that on or off, for a book that pairs wrongly with it. Its key can be set under Shortcuts.
- Pages turn two at a time; turning back, End and going back from the next book show the same pairs as forward.
  - So End shows the last page alone where paging forward reaches it alone: an odd number of pages leaves one with no partner, and so does a last page that is wider than tall. Two pages are shown at End only where they pair.
- CTRL with PageDown or PageUp turns one page, which shifts the pairing by one.
  - The page that comes in is paired with the page on screen beside it, or, where one of the two stands alone, with the page beyond it.
- "Show this page alone", under "Page" in the right-click menu, shifts it for good: that page stands alone in this book, and the pages after it pair up anew.
- Manga mode, the M key, lays out and scrolls pages from right to left.
- A book keeps the way it was set with M, and opens so again, whatever the books read since.
- A book never set either way opens the way M was last set on such a book.
- A book whose ComicInfo.xml gives `YesAndRightToLeft` as its Manga field opens in manga mode by itself; M turns it off for that book only.

## Continuous mode

![A book in continuous mode](images/mcomix-continuous.avif)

<sub>Shown: the same episode of Pepper&Carrot, pages 2 and 3 as one strip.</sub>

- Continuous mode, the V key or "View → Continuous mode", shows the book as one strip: the pages one below the other with no gap.
- A book of long strips opens in it by itself: one most of whose first pages are at least twice as high as wide. Turned off there, it is off for that book only. The [preferences](preferences.md#display-tab) turn this off.
- It is for webtoons and other long strips, whose pictures are cut anywhere, mid-panel included.
- Double page and manga mode are off while it is on. They come back as they were set when it is turned off.
- Scrolling goes on from one page into the next, and back, with no turn between them.
- The keys and buttons that turn a page scroll by the window's height instead. Smart scrolling goes straight down.
- Past the last page the next book opens, and before the first the previous one, as a page turn does.
- The page at the top of the window is the current page: the one the status bar and the title name, and the one Copy and Save take.
- A page marked "Skip this page" is left out of the strip.
- Rotating turns every page of the strip where it stands. The turn is not remembered for a page, and a page's remembered turn is not applied.
- Pages are not turned by their shape in it.
- The strip is half the window wide to begin with, every page at that width.
- Zoom in and zoom out change the width by a tenth of the window, from a tenth of it to twice its width. "Normal size" goes back to half.
- Zooming keeps the top of the view on the same part of the strip; CTRL and the mouse wheel keep the part under the pointer instead.
- That width is kept for strips alone. The fit modes are not offered, and the zoom of other books is not changed.

## Slideshow

- F5 starts it, as in GNOME's image viewer. It scrolls down the page at intervals, and turns to the next page where the page ends.
- By default it scrolls 50 pixels every three seconds.
- A delay of 0.05 seconds with a step of 1 pixel scrolls smoothly. Both are preferences.
- While it runs, MComix asks the desktop to keep the screen on: on Windows, and on Linux through the desktop portal, in the Flatpak too.
- Closing the book ends it, and so do the end of the last book it can go on to and the library or the archive editor taking the pages' place.

## Enhancing the image

"Image → Enhance image", the E key, sets brightness, contrast, saturation, sharpness and gamma, beside a histogram of the page as enhanced.

- They are in a card over the top right corner of the pages, which still turn under it; in fullscreen it stands below the button that leaves fullscreen.
- Dragging its title moves it. It opens where it was left until MComix closes.
- Where the pages are shorter than the card, its controls scroll between the title and the Reset, Revert and Save buttons, which stay in sight.
- E again, Escape, wherever the keyboard is, or its close button hides it.
- Its arrow keys move the slider that has the keyboard. The window's other keys still work, Page Up and Down, Home and End, plus, minus and Space among them.

- Gamma runs from 0.5 to 2. Above 1 it lightens the middle tones, below 1 it darkens them. Black and white stay as they are.
- "Automatically adjust contrast" stretches each colour band to the page.
- "Invert image colours", also CTRL+I and in the "Image" menu, shows the negative; like the other changes, it is kept for the next start only by "Save".
- Changes show at once on the pages, thumbnails, magnifying lens and library covers, for every book, until MComix closes.
- "Reset" takes every enhancement off, without saving.
- "Logarithmic scale" draws the histogram so that colours few pixels have still show.
- "Save" keeps the values for the next start; "Revert" goes back to the saved ones.

## Rotating and flipping

The "Image" menu, which the right-click menu has too:

- Turns the page 90° clockwise (R), anticlockwise (SHIFT+R) or 180°, and flips it horizontally or vertically.
- In double page mode both pages turn together.
- A page turned by hand is shown turned again whenever it comes round, also after a restart.
- Turning it back upright forgets it.
- A JPEG page's turn can be written into its file: see [editing](editing.md#in-the-main-window).
- Other pages are shown upright, unless "Keep transformation" (K) is on.
- Then every page gets the same turn, also after a restart, and none is remembered on its own.
- "Auto-rotate image" turns every page taller than wide, or wider than tall, 90° either way, until set back to "Never".
- It goes by what is shown: two pages side by side count as one wide page.
- It adds to a turn given by hand.
- Images whose metadata, such as an Exif tag, says which way up they go are turned that way while "Automatically rotate images according to their metadata" is set.

## Recent files and bookmarks

- Picking an entry in "File → Recent" or the "Bookmarks" menu closes the book and opens the one picked.
- A bookmark in the open book only turns to its page, keeping pages picked out and the undo history.
- A bookmark finds its page by the page's file, wherever sorting the archive has put it.
- Books of the same name in different folders are listed with as much of their folder as tells them apart: "Series A/chapter_01.cbz".
- A middle click on an entry starts a second MComix on it, at the bookmark's page.
- "Clear list", at the bottom of "File → Recent", empties it. Other programs' recent files stay.
- CTRL+D adds a bookmark; CTRL+B edits them.
- In "Edit bookmarks", the "Note" field under the list takes a few words on the selected bookmark. The menu shows them after the page.
- A bookmarked page has an orange ribbon on its thumbnail in the sidebar.
- "Remove bookmark", under "Page" in the right-click menu, removes that page's bookmark. It shows only on a bookmarked page.
- "Bookmarks → Remove this book's bookmarks" removes the open book's, after asking.

## Command line

Option | Does
-------|-----
`mcomix book.cbz` | Opens a book
`--page 42` | Opens at page 42: `mcomix --page 42 book.cbz`
`-f`, `-d`, `-m` | Starts in fullscreen, double page and manga mode
`-l` | Starts with the library open
`-b`, `-w`, `-h` | Starts with the zoom set to best fit, fit width or fit height
`--new-window` | Opens a window of its own where "Open files in the window that is already open" is set in the [preferences](preferences.md)
`-W debug -o mcomix.log` | Writes a log: see [Troubleshooting](troubleshooting.md#logs)
`--help` | Lists the other options

`-f`, `-d`, `-m`, `-l`, `-b`, `-w` and `-h` are for that start only: the next one opens as before. A book handed to a window that is already open takes none of them, only `--page`: add `--new-window` to start with them.
