# Architecture

warframeBuild computes optimized builds for Warframe primary, secondary and melee
weapons and shows them in the browser. This page summarizes how it works.

## What it computes

For each weapon:

- **Max damage**: highest burst DPS (average shot damage × effective fire rate) against a neutral target,
  with sustained DPS (including reloads) shown next to it.
- **Recommended**: one build to keep equipped for general play, without swapping mods per faction.
- **Single-target**: the Recommended search on one enemy, for boss fights: no crowd damage
  and Galvanized mods' kill stacks at 0, since nothing dies to feed them. Shown only when it
  picks other mods, exilus, arcane or evolutions.
- **Faction builds**: one build for each main faction (Grineer, Corpus, Infested, Corrupted,
  Sentient, The Murmur, Scaldra, Techrot).

Each build covers the 8 mod slots in slot order (element combinations depend on it), exilus,
arcane, Incarnon evolutions, the Kuva/Tenet/Coda bonus element and the forma needed to fit
the mods. Beside the build: Archon Shard, aura mod and riven advice.

Guns also get, where they apply:

- **Primer build**: for guns that spread status effects, scored by how much more damage
  follow-up hits do on the primed target and the enemies around it.
- **Frame build**: for Incarnon guns whose evolutions pay only while the Warframe meets a
  condition (Overshields, high Energy), the Recommended search with that condition met.

Melee weapons get Recommended, Single-target and faction builds for each mode (normal, slam
for slam weapons, throw for glaives), with melee arcanes and Incarnon evolutions.

Later versions add Warframe ability buffs, companions and an enemy picker that re-scores a
build against one chosen enemy (for information; builds stay optimized per faction).

## Scoring

- Recommended and faction builds are scored by **expected-damage time-to-kill** against a fixed
  set of representative Steel Path enemies (level 120), including armor, shields, armor strip,
  status effects, damage over time, reload and faction damage modifiers.
- A faction build minimizes the mean time-to-kill over that faction's enemies, so the slowest
  kills weigh most. Recommended maximizes the geometric mean, over the factions, of how close
  it gets to each faction's own build. Because those reference times are fixed, the search
  simply minimizes a weighted geometric mean of the factions' mean time-to-kill; the ratios
  are only shown on the page.
- Time-to-kill is the time of the event that kills: delayed damage (damage over time, Blast)
  counts when it lands. Fights are capped at 10 seconds; an enemy still alive scores by the share
  of its health removed, always worse than any kill, and is shown as "not killed in 10 s".
- Recommended and faction builds also count the damage that reaches the enemies around the
  target, at an assumed Steel Path crowd density: Gas clouds, Electricity chains, Blast
  detonations and a shot's explosion, with radial falloff. Kill rates on the target and the
  crowd add up into one cost per kill. Area radii and instance caps are status rules in
  `reference/`.
- Kill-triggered stacks (Merciless, Galvanized mods) follow the build's own kills: each enemy
  kind is fought as a clump of 20 from 0 stacks, kinds one after another, and each fight runs
  at the stacks the kills before it left, each stack timing out on its own timer. An enemy's
  time-to-kill is its clump's time per kill. Max takes its kill stacks from the Recommended
  fight. The search scores candidates at the kill times of the last search's winner, then
  searches again from the new winner until it repeats.
- A shot is scored in parts when the data splits it (impact and explosion), each with its own
  damage, status chance and area. Incarnon Form fires its own charges and then reverts to the
  normal form, carrying the target's status state across.
- The calculation is deterministic. Monte Carlo simulation is used only for testing and to show
  the spread of real fights.
- Every build lists its assumptions (headshots or body shots, enemy level, falloff, expected stacks
  for conditional effects, and similar), each with a link to its public source. The list is open
  by default, next to the results.
- A per-hit list shows each shot, damage-over-time tick and reload, so results can be compared
  with in-game damage numbers.

Damage formulas follow the WARFRAME Wiki pages "Damage/Calculation", "Calculating Bonuses" and
"Status Effect".

## Search

Builds are computed offline, not when a page is opened, with a fixed, deterministic evaluation
budget. When every legal build of a gun fits the budget, all of them are scored and the best is
labelled "optimal" within the stated search scope (for example: the two best bonus elements).
Otherwise a local search starts from the empty build and takes the best-improving move (add,
remove or swap a mod, change one choice) until none helps or the budget ends. It then climbs
once for every other arcane with that arcane fixed, so an arcane that wins early cannot hide a
better one, and ends with a free climb from the best build; that result is "best found". The
Max damage search also climbs from each pair of element mods, so the element combination it
finds first cannot hide a better one. The same data produces the same builds on any machine.

Builds are kept between releases:

- **Result gate**: when a code or data change touches a weapon, its stored build is probed
  with nearby moves under the new rules. If none is better, the build is kept; otherwise the
  weapon is searched again.
- **Seeds**: a search climbs from the weapon's stored builds first, so it never ends below
  them.
- **Reseed**: `build-all --reseed` searches every gun again with no gate, seeded with its
  stored builds, so a build the gate would keep can still leave a local optimum.
- **Weird-build check**: before a new release becomes current, its builds are compared with
  the release it replaces. A score that moves far more than the others of its build kind, a
  crowd kill rate the crowd model cannot reach (more than the target and the enemies around
  it), or a score that turns zero or non-finite stops the run until reviewed. `wfb sample`
  runs the same check on a small test set of guns before a full build.
- **Sharded build**: `build-all --shard I/N` searches one share of the weapons and keeps its
  builds for a later run to resume, so the search can run on many machines (a GitHub
  Actions workflow on the public mirror, 20 jobs); the release is then put together and
  published locally.

The budget is 20,000 evaluations per combat build, sized so a full `build-all` stays within
one overnight run on a 6-core laptop; the combat evaluator uses numpy. Measurements and the
workload are in `bench/README.md` (step 4.5 spike; step 8 re-measures with the real search).

## Data

| Source | Used for |
|--------|----------|
| [Warframe Public Export](https://content.warframe.com/PublicExport) (Digital Extremes) | Weapons, mods, arcanes, sentinels, item images |
| [WFCD warframe-items](https://github.com/WFCD/warframe-items) | Weapon polarities, weapon class, attack modes, falloff, arcane slots |
| [warframe-public-export-plus](https://github.com/calamity-inc/warframe-public-export-plus) | Mod and weapon compatibility tags, starter-mod flag (fields the Public Export lacks) |
| [WARFRAME Wiki](https://wiki.warframe.com) | Incarnon evolutions, faction damage modifiers, enemy stats, status rules, forced procs and burst data (weapon data modules), Archon Shards, riven ranges |

- Downloads are cached locally and never committed. Game images are never stored in the repository.
- Wiki pages and export-plus files are not fetched automatically. They are saved by hand and
  parsed locally.
- `wfb refresh` turns the downloads into validated, versioned data in `gamedata/`. `wfb check`
  reports which sources changed after a game update. A new gun or arcane whose data is not
  complete yet (for example not in WFCD) is left out with its reason; one the current data
  already has fails the refresh instead, so a broken source never removes guns from the site.
- The site never contacts these sources at runtime.
- Data, reference tables and computed builds are published together as one release; a failed
  or interrupted build keeps the previous release in service.

## Stack

- Backend: Python 3.12, FastAPI, uv. One process serves the API and the built frontend.
- Frontend: Vite, React, TypeScript, Tailwind, shadcn/ui, TanStack Query and Router, dnd-kit.
- The editor re-scores an edited build on the server (`POST /api/calc`). Builds can be shared
  by link.

## Code structure

The backend is split into layers. Every module belongs to exactly one layer, and a layer
imports only the layers listed for it. `tests/test_layers.py` checks the import rule, the
import direction inside `optimize`, and rule 4 (size, names, module groups) on every
`scripts/gates.sh` run, so they hold while a task grows.

| Layer | Owns | May import | Files and network |
|-------|------|------------|-------------------|
| `app/domain/` | Game rules and their types, one folder per game concept: `weapons/`, `damage/`, `status/`, `mods/`, `enemies/`; `families.py` (mod families) | nothing in `app` | none (pure) |
| `app/parse/` | Turning stat text into domain effects: mods, arcanes, set bonuses, Incarnon perks | `domain` | none (pure) |
| `app/gamedata/` | The published data contract: `gamedata/` schema and the loader that reads a dataset or release | `domain` | reads only |
| `app/optimize/` | Build search and scoring over loaded data | `domain`, `gamedata` | none |
| `app/answers/` | The page-ready answer per weapon and its response models: stored answers at build time, live `/api/calc` re-scoring; plain errors, no HTTP | `domain`, `gamedata`, `optimize` | none |
| `app/pipeline/` | Everything offline: downloads, source adapters, building and validating `gamedata/`, publishing, `check`, images, fixtures, `build-all` and releases | `domain`, `parse`, `gamedata`, `optimize`, `answers` | the only layer that downloads or writes files |
| `app/api/` | HTTP routes, HTTP error shapes and status codes, serving the frontend | `domain`, `gamedata`, `optimize`, `answers` | reads through `gamedata` |
| `app/cli/` | The `wfb` command: argument parsing only, one module per group of commands, calls the layers above | everything | via the layers |

Rules for placing code:

1. **New code goes into the layer that owns its job.** A game formula goes in `domain`,
   never in `api` or `pipeline`. A new top-level package means changing this table and
   `tests/test_layers.py` together.
2. **Game facts that change with updates live in data, not in code.** Damage types,
   factions, enemies, weapon categories and mod rules come from `gamedata/` or `reference/`.
   Code holds only one table per source that maps that source's encoding (DE damage slots,
   DE tags, WFCD type names) to our types, and an unknown value fails the refresh.
   A domain type such as `DamageType` is the single list of its values. Stable engine rules
   that no update has changed, such as the element combinations and the armor formula, may
   stay in `domain` code, each with its wiki source.
3. **Source encodings stay in `pipeline/`.** `pipeline/sources/` reads and checks the source
   files; `pipeline/build/` maps their records to `gamedata/`. `domain`, `parse`, `gamedata`,
   `optimize`, `answers` and `api` never see DE or WFCD field names or values. Mod and
   arcane stat text is `parse`'s designed input, not a source encoding.
4. **One module per entity or job.** A module over 300 lines fails the gates; it is split
   by concept into a subpackage named after that concept, not into flat siblings (checked
   in review: a split need not share a name prefix). A module `X` plus modules `X_*`,
   three or more in one package, fail the gates until they become subpackage `X/`; known
   groups are listed in `tests/test_layers.py` with the step that moves them, and an entry
   that no longer matches fails too. Names say the job: `common`, `utils`, `helpers` and
   `misc` fail the gates. Shared code stays inside its layer (e.g. `pipeline/errors.py`).
   Inside `optimize`, subpackages import in one direction: `fight` (evaluating a build in
   a fight) ← `scoring` (ranking builds) ← `advice` (shards, auras, rivens, tiers) ← the
   entry points directly under `optimize/` ← `melee`; `search` and `layout` are open to all.
5. **Tests mirror `app/`**: `tests/domain/damage/test_hit.py` tests `app/domain/damage/hit.py`.
6. **Inside a layer, code is grouped by game concept, not by kind of code.** Weapons,
   damage and elements, status, mods, enemies: each concept is one subpackage holding its
   types, enums and rules together, so a change to one concept stays in one folder. No
   folder per kind of code (`enums/`, `types/`, `models/`, `constants/`): it spreads one
   concept over many folders. A module that mixes several concepts is split along them
   (checked in review: the gates cannot see a flat pile without a shared name prefix).
7. **One owner per vocabulary and per-kind behaviour.** A value, or a branch on it, used in
   more than one file has one owner, so adding or changing a value touches one or two
   places: one definition imported everywhere; a table or one object per kind instead of
   `if x == "..."` chains in several places; one object that owns a variation (such as a
   weapon's Incarnon form). A value used in one file only stays local. Game vocabularies
   (weapon types, elements, status, mods, arcanes, forms, modes) get an owner from the
   start, since they spread. Review asks: adding one new value, how many files change?

`bench/` holds performance measurements outside `app/`: nothing in `app/` imports it, and its
stand-in mechanics are not game rules.

The old `app/data/` package was split into these layers in step 3d (models and loader →
`gamedata`, everything offline → `pipeline`, the command → `app/cli/`); the gates fail if it
comes back.

## Licences

Code: GNU AGPL-3.0. Data: Digital Extremes content under the Warframe Content Policy (non-commercial);
WFCD- and export-plus-derived data under MIT; WARFRAME Wiki-derived data, and the builds computed from it, under
CC BY-NC-SA 3.0. See [NOTICE](NOTICE).

This is a free, non-commercial fan project, not affiliated with Digital Extremes.
