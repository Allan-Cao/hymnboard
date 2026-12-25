# Theme files

Use the [theme design brief](taste-prompt.md) to commission a seasonal collection.

```
themes/mytheme/        the folder's name is the theme's name
  theme.toml
  fonts/Regular.ttf    both from one family, not variable fonts
  fonts/Italic.ttf
  OFL.txt              the font's licence; keep it out of fonts/
  background.jpg       optional picture behind a slideshow's title (or .png, .webp)
```

Only share fonts whose licence allows it.

The first five keys of `theme.toml` are required. The rest are shown with their defaults.

```toml
background = "#EEE7D8"
lyrics = "#1F1B16"
accent = "#9A2B22"  # title and refrains
label = "#6F665A"   # "VERSE 1" in the corner
size = 64           # lyrics, in pixels on a 1920x1080 slide

[video]             # words over a clip; slides.txt can override blur, dim and style
blur = 14
dim = 0.2
style = "band"      # or "shadow"
lyrics = "#EEE9DF"
accent = "#D9C9A8"
label = "#8E99A3"

[youtube.hymn]      # youtube.txt for a recording with words
title = "{title} - Organ Accompaniment / Hymn / Lyrics"
description = """
Organ Hymns for Congregational Singing
{subtitle}

{lyrics}"""

[youtube.piece]     # and without
title = "{title} - {composer}"
description = """
{title}
{subtitle}"""
```

`{composer}` is the subtitle up to the first parenthesis.
