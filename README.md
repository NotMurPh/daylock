<h1 align="center">Daylock</h1>
<p align="center"><b>Daytime Midtown and Hideout for Deadlock</b></p>

<p align="center">
  <a href="https://notmurph.github.io/daylock/"><b>⬇ Install with Deadlock Mod Manager</b></a>
  &nbsp;·&nbsp;
  <a href="https://github.com/NotMurPh/daylock/releases/latest">Manual download</a>
</p>

## Overview

Every MOBA is set at night time and well I got tired, day just looks way better.
Daylock turns Deadlock's Midtown and Hideout into a sunny afternoon.

## Video

[![Watch the Daylock video on YouTube](images/00_video.jpg)](https://youtu.be/34hZJOcqCVo)

▶ [Watch on YouTube](https://youtu.be/34hZJOcqCVo)

## Features

- **Real sunlight:** buildings and props cast real shadows, and sun comes in through windows
- **~7% more FPS:** the night storm and smog effects are gone, so there's less to render
- **Not an unfair advantage:** walls, cover (vent steam, plaza fog), items and spawns are untouched
- **Blue sky** with clouds instead of the night sky
- **Night lights toned down:** lamps and neon don't glow like it's midnight, abilities look the same
- **Also includes the Hideout,** practice hall too
- **One-click install and updates** through Deadlock Mod Manager

## Screenshots

| | |
|---|---|
| ![](images/01_hideout_hall.jpg)<br>Hideout | ![](images/02_hideout_practice.jpg)<br>Hideout practice hall |
| ![](images/03_midtown_rooftop.jpg)<br>Midtown rooftops | ![](images/04_midtown_lot.jpg)<br>City garage lot |
| ![](images/05_midtown_bridge.jpg)<br>Oracle bridge | ![](images/06_midtown_park.jpg)<br>The park |
| ![](images/07_midtown_garden.jpg)<br>Park steps | ![](images/08_midtown_fight.jpg)<br>In a fight |
| ![](images/09_midtown_plaza.jpg)<br>The plaza | ![](images/10_midtown_chinatown.jpg)<br>Chinatown |

## Dusk02 (optional sunset look)

A sunset version, as asked for in [issue #1](https://github.com/NotMurPh/daylock/issues/1): Deadlock's own `sky_dl_dusk02` sky with the
Daylock lighting. It's its own mod, so you pick one: normal Daylock or Daylock Dusk02.

- **Hazy golden sunset sky,** the game's own dusk02 sky
- **Golden sunlight** with long sun patches down the streets, **blue sky light in the shade**
- **Crisp ray-traced shadows,** no haze on buildings
- **Midtown and the Hideout,** same rules as Daylock: walls, cover, items and spawns are untouched

| | |
|---|---|
| ![](images/dusk02_court.jpg)<br>Basketball court | ![](images/dusk02_park.jpg)<br>The park |

## Install

**Deadlock Mod Manager** ([Nightly build](https://github.com/deadlock-mod-manager/deadlock-mod-manager/releases/tag/nightly) needed for now, the regular 2.3.0 release doesn't have
custom mod sources yet): open the [install page](https://notmurph.github.io/daylock/) and click **Install Daylock** or **Install Daylock Dusk02**.
Or add this source under Settings > Mods > Mod sources, it has both:

```
https://notmurph.github.io/daylock/dmm-source.json
```

**Manual:** download `Daylock_v1.2.1.zip` or `Daylock_Dusk02_v1.2.1.zip` from [Releases](https://github.com/NotMurPh/daylock/releases/latest)
and put the `pak99_dir.vpk` inside it in `Deadlock\game\citadel\addons\` (rename it if you already have a pak99).

Only one Daylock version can be on at a time.

## Game updates

If an update doesn't change the maps, Daylock keeps working. If it does, turn it off and wait for me to update it.

## Source code

The code that builds Daylock is in [source](source/), MIT licensed: the build, the test tools and the packaging.
It makes the day maps from your own Deadlock install, so there are no game files in it. How to build, test and
package it is in [source/README.md](source/README.md).

## Credits

Made by Murphy, built with [Claude](https://claude.com/claude-code).
