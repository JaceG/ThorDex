# Filters

One set of filters is shared by the Map and the Pokédex. They live in
`src/local/thor/mmochecklist/Filters.java`. Every chip has three states: off, show only, hide.

## On

| Filter | Judges | Notes |
|---|---|---|
| Pokémon name | the Pokémon | The search box on the Pokédex tab is this same filter. |
| Type | the Pokémon | Hiding a type hides every Pokémon that has it, dual types included. |
| Rarity | each encounter | Very Common, Common, Uncommon, Rare, Very Rare, Special, Lure, Horde. |
| Method | each encounter | Grass, Water, Cave, Rocks, Inside, the three rods, Honey Tree, Dark Grass, Fishing, Shadow, Dust Cloud, Headbutt. Hordes are not a method chip; use the Horde rarity. |
| Time of day | each encounter | Morning, Day, Night. An encounter passes if it appears at any time still allowed. |
| Season | each encounter | Encounters marked "Any" are there in every season. |
| City and POI markers | the map | A plain on/off switch. |

How the multi-valued ones work:

- **Rarity** is judged per time of day, because one encounter can be Very Common by day and Uncommon at night.
  "Show only" passes it if any of its rarities is picked. "Hide" removes it only when every rarity it has is hidden.
- **Rarity words come from the percentage:** 20% and up Very Common, 10 to 20 Common, 5 to 10 Uncommon, 2 to 5
  Rare, under 2 Very Rare. Team Synergy's words were matched against PokeMMO Hub's percentages row by row on
  2026-11-26, and about 94% of rows fell in these bands (the rest look like rows the match paired wrongly).
- **The Pokédex list** is narrowed by name and type always, and by rarity, method and time once one of those is set.
  Season alone doesn't hide Pokémon from the list; it only chooses which rows an entry shows.
- **The map** lights up a place when one or more Pokémon there pass the filters, once a name, type, rarity or
  method is set. Time of day and season still decide what counts as a match, but by themselves they light
  nothing up: with only "Day" set, nearly every place would be lit.

## The Now button

Sets time of day and season to what the game is showing.

- **Clock:** the game runs four times as fast as UTC, from midnight UTC. Checked against the running game three
  times on 2026-11-26 (17:15, 17:54 and 20:18, all exact).
- **Time bands:** Morning 04:00 to 10:59, Day 11:00 to 20:59, Night 21:00 to 03:59. From one fan site's PokeMMO
  clock (pikammo.fr); not checked in game at a boundary.
- **Season:** by the real month: January, May, September are Spring, then Summer, Autumn, Winter in turn.
  One reading (November was Autumn); the rest follows the usual Pokémon rule.

## Switched off (Jace, 2026-11-26)

Each is a real entry in `Filters.java` with `enabled` set to `false`. Its data is already imported into
`assets/dex.db`. To turn one on, change `false` to `true` on its line, fill in its values where the list is
empty, and add its check to `rowPasses` or `monPasses`.

| Filter | Line in `Filters.java` | Data | Still to do |
|---|---|---|---|
| Horde size | `hordeSize` | `location.horde` (3 or 5) | Nothing: its check is already in `rowPasses`. |
| Egg group | `eggGroup` | `pokemon.egg_groups` | List the groups as values; read the column in `Dex.all()`; check in `monPasses`. |
| Held item | `heldItem` | `pokemon.held_items` | Same as egg group. |
| Shiny tier | `shinyTier` | not imported | Import Team Synergy's tier list (`tier_pokemon` script on their site), then as egg group. |
| Suggested paths (map layer) | `PATHS_ENABLED` | `path` table | Draw the paths in `MapView`; add a switch beside the markers one. Only Johto has a path. |
