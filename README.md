# ThorPokeMMODex

**A story checklist, Pokédex and region maps for PokeMMO, made for the AYN Thor's two screens.**

A companion app for playing [PokeMMO](https://pokemmo.com) on a two-screen Android handheld like the AYN Thor. Keep the
game on one screen and, on the other, tick off the story step by step, look up where any Pokémon lives, and see what
you can catch on the route you're standing on.

[![Watch the 2½-minute tour](docs/tour-preview.gif)](https://github.com/JaceG/ThorPokeMMODex/releases/download/v1.2.0/ThorPokeMMODex-tour.mp4)

**[🌐 thorpokemmodex.vercel.app](https://thorpokemmodex.vercel.app)** · **[▶ Watch the full tour (2 min 36 s)](https://github.com/JaceG/ThorPokeMMODex/releases/download/v1.2.0/ThorPokeMMODex-tour.mp4)**
· **[⬇ Download the latest APK](https://github.com/JaceG/ThorPokeMMODex/releases/latest/download/ThorPokeMMODex.apk)**

![The app on the AYN Thor's top screen, with PokeMMO below](docs/thor.jpg)

## What it does

### Story checklist
The whole storyline for Kanto, Johto, Hoenn, Sinnoh and Unova (2,867 steps), split under place headings. Tick a step
and it's saved per character. **Next step** jumps to where you are, and tapping a heading opens that place on the map.

| | |
|---|---|
| ![Checklist](docs/screenshots/checklist.jpg) | ![A heading opens the map](docs/screenshots/heading-map.jpg) |

### Pokédex
720 Pokémon with sprites, types and every regional dex number. Browse as a list or swipe through a carousel. Each entry
shows where it's found (method, levels, season, and the chance by morning, day and night) and its catch odds with
every ball.

| | | |
|---|---|---|
| ![Pokédex list](docs/screenshots/dex-list.jpg) | ![Where it lives](docs/screenshots/entry-locations.jpg) | ![Catch odds](docs/screenshots/entry-catch.jpg) |

### Region maps
Every region with its caves and islands. Tap a route to list what lives there with its odds, or use **Show on map** in
an entry to light up everywhere a Pokémon is found.

![Map](docs/screenshots/show-on-map.jpg)

### Filters that show *and* hide
One set of filters for the Pokédex and the map: name, type, rarity, encounter method, time of day and season. Tap a
chip once to show only that, twice to hide it. **Now** sets the game's current time of day and season.

![Filters](docs/screenshots/filters.jpg)

### Both screens
Four layouts for the big screen, each two panes side by side. **Swap screens** trades the game and the app between
the screens in one tap.

| | |
|---|---|
| ![Hunt: map and the Pokémon at a place](docs/screenshots/hunt.jpg) **Hunt:** the map and what lives where you tap | ![Story](docs/screenshots/story.jpg) **Story:** the checklist and the Pokémon at your next step |
| ![Browse](docs/screenshots/browse.jpg) **Browse:** the Pokédex list and an entry | ![Compare](docs/screenshots/compare.jpg) **Compare:** catch rates beside locations |

On the top screen the Thor's buttons work too: L2 and R2 pick a pane, the d-pad scrolls or pans, L1 and R1 zoom the
map or step through Pokémon, A shows the open Pokémon on the map and B goes back.

## Install

1. On your Android device, open the
   [latest release](https://github.com/JaceG/ThorPokeMMODex/releases/latest) and download
   `ThorPokeMMODex.apk`.
2. Open it. Android asks once whether your browser may install apps; allow it, then tap **Install**.

Needs Android 8.0 or newer. It's built for the AYN Thor's two screens; on a one-screen device everything works
except the top-screen layouts. It has only been tested on the Thor.

## Updates

The app checks for a new release when you open it (at most every six hours), or when you tap **Check for updates** on
its start screen. If there is one it shows what's new and offers to update; the first time, Android asks you to allow
installs from ThorPokeMMODex. Your characters and ticked steps are kept.

## Credits

- **Story steps:** MightyBoxer's PokeMMO storyline guide, via BirdKeeperSneg's Story Progress Tracker.
- **Pokédex data, encounter tables and sprites:** [PokeMMO Hub](https://pokemmohub.com).
- **Region maps, place shapes and markers:** [Team Synergy](https://synergymmo.com/region-maps/).

All used with their permission. Thank you!

This is a fan project, not affiliated with PokeMMO, Nintendo, Game Freak, Creatures or The Pokémon Company. Pokémon
names, sprites and related art belong to their owners.

## Building it yourself

There's no Gradle: `build.sh` compiles with the Android SDK's own tools (build-tools 37, platform android-37) and
Android Studio's bundled Java, runs a self-check, and signs the APK. Signing needs your own key in `signing/key.jks`,
with its password in `signing/password`. An APK signed with a different key can't update copies installed from these
releases.

`tools/import_data.py` rebuilds the bundled Pokédex and map data from the sites above.

## License

The app's code is under the [MIT License](LICENSE). The bundled data, sprites and maps listed under Credits are **not**
covered by it: they belong to their owners and are included with their permission for this app only.
