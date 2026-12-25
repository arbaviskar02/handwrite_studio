# Custom Font Slots (`fonts/custom/`)

Drop your personal `.ttf` or `.otf` font files into this folder to populate the 4 slots configured in [`config/fonts.json`](../../config/fonts.json):

| Slot | Default Filename | Role (Element Mode) |
| :--- | :--- | :--- |
| `blend` | `anant_neat_blend.ttf` | Prose / body text |
| `playpen` | `PlaypenSans-Regular.ttf` | Inline code, fenced blocks, technical fallback |
| `cursive` | `user_cursive.ttf` | `#`/`##` headings, blockquotes, callouts |
| `wildcard` | `wildcard.ttf` | Swappable 4th slot |

Validate any font before promoting it into a slot:

```bash
python3 handwrite_studio.py --validate-font ./fonts/custom/anant_neat_blend.ttf --validate-out out/font_check.png
```

To validate and automatically copy + update `config/fonts.json`:

```bash
python3 handwrite_studio.py --validate-font /path/to/MyFont.ttf --promote-slot wildcard
```

When a custom file is absent from `fonts/custom/`, `handwrite_studio` falls back cleanly to that slot's cached preset (`fallback_preset` in `config/fonts.json`).
