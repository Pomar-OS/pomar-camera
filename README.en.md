[🇧🇷 Português](README.md) · 🇺🇸 English

# Pomar Mirror

Photos and videos with your camera, with a countdown, screen flash and 16 live effects.

Part of **[Pomar OS](https://github.com/Pomar-OS/pomar-os)**, which brings the Mac way of working to any computer running Ubuntu 24.04, especially old Macs. Development happens in `pomar-os`; this repository is a copy synced on every release, for anyone who wants to study or reuse just this program. The interface is in Brazilian Portuguese (in Pomar OS this app is called **Espelho**).

## What it does

- Three modes: four photos in a row (2×2 grid), a single photo and video with sound (MP4)
- Live effects: Sepia, Black & White, Colored Pencil, Thermal Camera, X-Ray, Pop Art, Comic Book, Bulge, Twirl, Light Tunnel, Fish Eye and more
- Photos are saved in Imagens ▸ Espelho (Pictures ▸ Espelho); Delete moves them to the Trash
- Without a camera, the app says so and disables the button

## Shortcuts

| Shortcut | What it does |
|---|---|
| ⌘T | take photo |
| ⌘E | effects |
| ⌘← / ⌘→ | change effect |

## Use

The easiest way is to install the whole of Pomar OS: see the [install guide](https://github.com/Pomar-OS/pomar-os/blob/main/docs/INSTALL.en.md).

To study or run just this program on Ubuntu 24.04 with KDE Plasma 5, the code is in `src/` (with `src/comum/`, the library shared by the apps). Dependencies for each app are listed in step `75-macos.sh` of pomar-os.

The names shown on screen come from the brand package (`src/comum/marca.py`).

## Tests

The `teste_*.py` files run headless (`QT_QPA_PLATFORM=offscreen`) with fake data and services.

## License and authors

GPL-3.0. Created by **Alan Grossi** and **Claude** (Anthropic), 2026.

