# Preferences

F12 or CTRL+comma opens the dialog. Six tabs: Appearance, Behavior, Navigation, Display, Advanced, and Shortcuts, the keybinding editor ([Keyboard and mouse](shortcuts.md#changing-keys)).

- A preference that does nothing while another is off is grayed, such as the click zones while left clicks turn no page.
- A path that leads nowhere is marked with a warning sign in its field. "~" is the home folder.
- Changes apply at once, except the language, the number of thumbnail threads and "Open files in the window that is already open", which are read at start.
- Picking a language offers to restart MComix, keeping the book, page and window size. Declining keeps the choice for the next start.

## Appearance tab

Language, colors, thumbnails and fullscreen.

Option | Explanation
-------|------------
Language (needs restart) | "Auto-detect (default)" follows the system.
Theme | "Follow the system", "Light", "Dark", or "Pitch black", dark with black backgrounds, for OLED screens. The library's covers are shown on the scheme's ground.
Hide the pointer after (in seconds) | Once the mouse rests over the page in fullscreen; in a window it stays. The Leave fullscreen button goes with it. 2 by default; 0 keeps both.
Use this color as background | The color behind the page.
Use dynamic background color | A color taken from the page's edges instead: a page with a white border is shown on white. The default, for the page and for the thumbnails.
Use checkered background for transparent images | A gray checkerboard behind transparent parts, instead of white.
Use this color as the thumbnail background | The color behind the sidebar's thumbnails.
Show page numbers on thumbnails |
Thumbnail size (in pixels) | 80 by default.
Thumbnail border width (in pixels) | The frame round the sidebar's thumbnails and the library's covers. 1 by default; 0 draws none.
Start in fullscreen |
Automatically hide all bars in fullscreen | Menu bar, toolbar, status bar, thumbnails and scrollbars go away in fullscreen.
Page number in fullscreen | The pages on screen and their number, lower right: "Never" (the default), "Always", or "For a few seconds after a page turn".
Show the time beside the page number | The hour and minute after the page number, for reading in fullscreen without the desktop's clock. Off by default.

## Behavior tab

What opens at start, and how books are remembered and saved.

Option | Explanation
-------|------------
Reopen the last book read | Started without a file, reopen the one open last, at the picture that was shown.
Show the library at start | As `-l` does: the library takes the place of the pages at start, also over the book reopened, to pick the book there. A book named on the command line, such as one opened from a file manager, is shown instead.
Show the library while no book is open | The window shows the library's covers where the pages would be, until a book opens. On by default; see [Library](library.md).
Open files in the window that is already open | A book opened from a file manager or command line goes to the running MComix. Off by default. Read at start; needs a D-Bus session bus.
Remember recently opened files | Keeps File → Recent and each book's last page, stored two seconds after the last page turn. On by default. Turning it off offers to clear both.
Open "Save page as…" in the folder last saved into | Otherwise it opens in the home folder.
Save an edited archive as | "A ZIP, where it is one; others through Save as" (the default), "The format it was opened in", or "Always a ZIP, replacing other formats"; see [The format a save is written in](editing.md#the-format-a-save-is-written-in).
Make pages smaller without loss when saving an archive | PNG and GIF pages are written as WebP where every pixel is kept; see [Make pages smaller without loss](editing.md#make-pages-smaller-without-loss). Off by default.
Keep the original dates when saving an archive | The saved file keeps the dates of the archive it was made from; see [Keep the original dates](editing.md#keep-the-original-dates). Off by default.
Keep empty folders and comments when repacking as ZIP | "Repack as ZIP" carries over a ZIP's empty folders and comments; see [Repack as ZIP](free-up-space.md#repack-as-zip). On by default.
Comment file extensions | Which files in an archive count as comments. txt, nfo and xml by default.
Make pages smaller without loss | A step of [Free up space](free-up-space.md), ticked in its question. This and the next five are what the question begins with, and it keeps its last answers here. On by default.
Repack as ZIP | The same for [Repack as ZIP](free-up-space.md#repack-as-zip). Off by default.
Also write books that have damaged files, leaving those files out | See [Damaged books](free-up-space.md#damaged-books). Off by default.
Page height limit, in pixels | Higher pages are oversized: see [The limit](free-up-space.md#the-limit). 4320 by default.
WebP quality | Of the pages shrunk. 90 by default.
Least saving to shrink a book, in percent | A book that would save less keeps its pages. 25 by default.
Make books smaller when they are added to the library | The options above are used without asking on each archive new to the library; see [Books added to the library](free-up-space.md#books-added-to-the-library). Off by default.
Shrink the oversized pages of those books too | Loses detail, like [Shrink oversized pages](free-up-space.md#shrink-oversized-pages); the originals go to the trash. Off by default.
Prompts answered for good | Every prompt whose answer can be remembered, with its answer. "Do not ask again" sets an answer here; "Ask every time" takes it back. "Ask every prompt again", under them, takes back all of them at once.

## Navigation tab

![The Navigation tab of the preferences](images/mcomix-preferences-navigation.avif)

Scrolling, page turns, the order of books and the slideshow.

Option | Explanation
-------|------------
Use smart scrolling | Space and the mouse wheel follow a comic page's reading order: sideways, down, sideways again. A page that cannot scroll sideways scrolls down only; see [Scrolling and the lens](reading.md#scrolling-and-the-lens).
Arrow key step (in pixels) | 50 by default.
Mouse wheel step (in pixels) | 50 by default.
Space key step (in percent of the page) | 50 by default.
Turn the page when scrolling past its edge | Scrolling past a page's end, with the wheel or the arrow keys, turns it.
Steps past the edge before the page turns | Scrolls past a page's end before it turns, so reaching the bottom does not turn it by accident. 3 by default, at least 1.
Count the steps also when the page fits | A page that fits the window turns on the first step past it. With this, it takes as many steps as the line above says. Off by default.
Wheel pause after a page turn (in milliseconds) | Keeps a wheel that spins on from turning several pages. 0, by default, ignores nothing.
Flip pages with a left click | A left click turns to the next page. Off, SHIFT+LeftMouse and ALT+RightMouse still turn pages.
Where a click lands | With the one above: "Anywhere: the next page" (the default), "Halves: back and forward", or "Thirds: back, fullscreen, forward", the middle third entering or leaving fullscreen. Manga mode swaps left and right.
Skip pages that cannot be shown | Turn past a damaged or unreadable page, instead of showing the broken-image icon. Off by default.
Open the next book past the last page | Past the last page, open the next archive in the directory; past the first, the previous one. A RAR in volumes counts as one.
Go on into the next folder | Past the last book in the directory, open the next directory with a book; past the first, the previous one. The walk stays on the shelf, the directory above the one opened by hand.
Open the previous book at its first page | Instead of its last file, which is shown from its bottom.
Open the previous folder at its first page | Instead of its last file.
Open a folder with the folders in it as one book | A folder is read with the folders in it, two levels down: `Series/Volume/Chapter` opened at `Series` is one book. Off by default.
Sort files in a folder by | "No sorting", "File name", "File name (GLib)", "File size" or "Last modified", and direction. Not the order inside an archive.
Sort pages inside an archive by | Order of files inside an archive, and direction. "Natural order" reads numbers: Page1, Page3, Page20. "Literal order": Page1, Page20, Page3. "Descending" reads a book from its last page to its first.
Slideshow delay (in seconds) | 3 by default.
Slideshow step (in pixels) | How far each slideshow step scrolls: forward if positive, back if negative, a page turn if 0. 50 by default.
Let the slideshow go on to the next book |

## Display tab

Double page mode, page sizes, scaling, color and the lens.

Option | Explanation
-------|------------
Turn two pages at a time | Turn two pages at a time while two are shown. CTRL with PageUp or PageDown always turns one. Off, each turn moves one page, and End shows the last two together, unless one of them is shown alone.
Show a page alone | When double page mode shows one page: "Never", "Only for title pages" (the cover), "Only for wide images", or "Always" (both).
Page auto-resizing | How two pages of different sizes are fitted side by side: "Prefer same scale", "Prefer same size" or "Fit to same size".
Space between two pages (in pixels) | 0 to 100; 2 by default.
Open long strips in continuous mode | A book most of whose first six pages are at least twice as high as wide opens in [continuous mode](reading.md#continuous-mode). On by default.
Width for wide pages (in pixels) | "Fit size mode" scales a page wider than high, such as a spread, to fit within this width and the height below. 3790 by default.
Height for wide pages (in pixels) | 960 by default.
Width for other pages (in pixels) | Every other page fits within this width and the height below. 1450 by default.
Height for other pages (in pixels) | 1800 by default.
Zoom steps to double the size | Steps of the zoom keys, of CTRL and the mouse wheel, or of a pinch that double the size: 4 by default, 1 to 16.
Automatically rotate images according to their metadata | Such as an Exif orientation tag. Thumbnails, the file chooser's preview and library covers turn the same way. Thumbnails in the desktop's shared store stay upright, as other programs expect.
Animation mode | "Normal" plays an animated image; "Never" shows its first frame. P pauses; ] and [ change the speed.
Scaling quality | "Nearest (pixel art)", "Normal (fast)", "Bilinear", "Bicubic" or "Lanczos (slow)", the default. Slower means sharper. Lanczos keeps fine lines and draws no moiré from screentones.
Screen color profile | The screen's ICC profile, typed or chosen with the button beside it. Pages are converted into it from sRGB. Empty, the default, converts nothing.
Rendering intent | How colors the screen cannot show are fitted in: "Perceptual" (the default), "Relative colorimetric", "Saturation" or "Absolute colorimetric". Only with a screen color profile.
Lens size (in pixels) | The side of the square lens. 200 by default.
Magnification factor | 2 by default.

## Advanced tab

Threads, the folder for unpacking, and caches.

Option | Explanation
-------|------------
Extraction threads | For formats more than one thread can unpack, such as ZIP and PDF. "Auto" (0), the default, is one per processor. Each PDF thread runs a process of about 130 MB, so for PDFs "Auto" also keeps to a sixteenth of the memory.
Thumbnail threads | Read at start. "Auto" (0), the default, is one per processor.
Unpack books in | The folder archives are unpacked into while they are read, such as a RAM disk, typed or chosen with the button beside it. Empty, the system's temporary folder. Takes effect with the next book.
Pages to keep in the cache | 7 by default. "All" (-1) caches the whole book; a large number can run MComix out of memory.
Store thumbnails for opened files | In the freedesktop.org thumbnail directory that file managers and other programs share.
