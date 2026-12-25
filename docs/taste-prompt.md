# Brief for a theme designer

Design a small, cohesive collection of distinct hymnboard themes for the liturgical year and other kinds of organ
recordings. Consider Advent, Christmas, Epiphany, Lent, Holy Week, Easter, Pentecost and Ordinary Time, along with spiritual songs,
instrumental pieces and recordings suited to general use. Treat these as needs to assess, not a mandatory theme per
occasion. Explain where one theme can serve several uses and where a separate design earns its place.

Read README.md, docs/themes.md and the existing themes first. Explore the titles and metadata in the local hymn
collection for the range of recordings, including spiritual songs. Keep personal details and church footage out of
any public output. Preserve the user's recordings and hymn folders.

Propose a considered palette, typography and visual character for each theme, with a brief reason and examples of
when to use it. Make the designs feel at home together while clearly different from the existing themes. Respect
liturgical associations without assuming every church follows the same colour customs. Prioritize readable lyrics,
strong text contrast, and an appropriate mood over decoration. Check title, verse, refrain and label contrast in both
landscape slideshows and landscape and portrait videos.

Work within the theme format in docs/themes.md. Account for the required colours and size, video colours, and regular
and italic fonts from one family. Suggest only fonts that can be redistributed with their licence. Any optional title
background must be licensed for redistribution and must not interfere with legibility. Do not assume theme settings
support features that the renderer does not provide.

Give each theme a short folder name and supply an example theme.toml, font sources and suggested usage.
Pair the strongest choices with representative recordings from the collection in a private listening guide. Render representative previews
using scratch copies, including a long verse and a refrain, and review them at normal viewing size. Share the previews
and your recommendations for approval before adding or replacing shipped themes.

Example theme toml:
# Dark blue-grey, warm light text
# To make your own theme, copy this folder, rename it (its name is what `theme:` in slides.txt says) and edit this file.
# Optional: a background.jpg beside it, and [video], [youtube.hymn] and [youtube.piece] sections (see docs/themes.md).
background = "#1E2A33"
lyrics = "#EEE9DF"
accent = "#D9C9A8"  # title and refrains
label = "#8E99A3"  # corner label
size = 72  # lyrics, px on a 1920x1080 slide

with fonts folder with italic.ttf and regular.ttf