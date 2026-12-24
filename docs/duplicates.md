# Find duplicates

![Find duplicates with one group of copies, one kept and three ticked](images/mcomix-duplicates.avif)

<sub>The pages are from "The Potion of Flight", episode 1 of [Pepper&Carrot](https://www.peppercarrot.com/) by David Revoy, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), scaled down.</sub>

"Find duplicates" looks for copies among the books on show, whatever is selected.
It is in the library's right-click menu under "Free up space".
The books on show are the whole library under "All books", or a collection, or what a search found.

It reads the first six pages of each book, blank pages not counted.
In a large library that takes minutes.
What it read is kept in the library, so the next search reads only the books added or changed since.
Stop compares what was read so far.
Stop while the books are compared lists the copies found so far.

A symbolic link to another book on show, or another name of its file (a hard link), is no copy and is left out: it takes no room.

## Kinds of copy

Each group is listed under its kind.

| Kind | What matches | Example |
|---|---|---|
| The same file | The files are identical | A book downloaded twice |
| The same pages packed again | The pages are the same, the archive is not | A CBR repacked as a CBZ |
| Pages that look the same | The pictures look alike | A book scanned again, cut a little closer, tagged by a scanner, shrunk, recompressed, turned or mirrored |

Some pages are no reason to take two books for copies:

- a page that many books share, as a group's credits page, or a page with nothing on it
- two pages that a third book holds as well, as the credits and recruitment pages in front of each chapter of a series

A book of a single page, as a cover on its own, joins no group where books unlike each other both hold that page.

### Covers alone

"Also list books whose covers alone look the same", above the list, adds a fourth kind for going through by hand.
It lists books whose first or second page is the same picture and nothing else.
Those are a copy whose pages after the cover were taken out, or another volume or edition behind the same cover.

- They join the groups of their copies, and none of them is ticked.
- A page that more than four books share, as a group's credits page, is not taken for a cover.
- The tick is remembered.
- Turning it on or off lists the groups again without reading the books again.

## The list

Each book is listed with its cover, name, folder, size, pages and the size of its first page.
In each group the copy to keep is marked: the one of most pages, then of the largest pages, then the smallest file.
The others are ticked.
The ticks can be changed.

| Button | Does |
|---|---|
| "Untick all" | Clears every tick |
| "Tick recommended" | Ticks every copy but the one to keep again. A group whose ticks were changed by hand gets back the ticks given it, even after "Untick all". |
| "Select in library" | Closes the window, shows the library and selects the books ticked, to move them with the commands in [Library](library.md) |
| "Put all in a collection" | Puts every book listed, ticked or not, into the collection "Duplicates", made if there is none, to go through later |
| "Remove" | Opens a menu of removals for the books ticked, each asked first |

Activating a book's row opens it in the window in the library's place, and the list stays open; "Select in library" shows the library again.

### Remove the copies

The "Remove" button's menu holds the covers' own three removals:

- "Remove from the library" takes the books out of the library and leaves their files where they are.
- "Remove and move to the trash" moves their files to the trash as well.
- "Delete permanently" deletes them for good.

Neither of the last two takes the last copy: where the copies of a group left unticked are not on the disk any more, its ticks are cleared and the window names the missing files. A group with every copy ticked is deleted whole.

The rows of the books removed are grayed out.
