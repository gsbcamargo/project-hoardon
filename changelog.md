# Project Hoardon changelog

## Unreleased

### Survey recovery

On a run that used to reload with just 18 stops after two pauses, **Load latest batch** now restores all 50 without counting repeated clues twice.

| During a run | What to expect |
| --- | --- |
| Taking a break | Before your first pickup, you can pause for up to a minute between groups if you stay put. Longer breaks work when inventory messages account for the extra surveys. |
| Correcting a skipped slot | Stay put and reopen the whole batch in bag order to correct the list and overlay. If you skipped slot 1, wait ten seconds before starting over. |
| Rechecking surveys on the move | Your unfinished route stays intact when the clues match the batch. |
| Collecting at the Surveying XP cap | Each `collected!` message still counts as one pickup, even with bonus loot or Mining XP. |

Leaving the area stops live tracking, but you can recover the route from the current log until you sign out.

1. Return to the area and choose **Load latest batch** before adding, opening or collecting surveys.
2. Stand still and reopen two different surveys to update your position.

### Linux map overlay

To avoid blank captures on XWayland, Hoardon now reads the map and player arrow directly from the game window.

Install `xdotool`, keep one Project Gorgon window visible and restart Hoardon. See [Linux display options](CLI.md#linux-display-options) for backend settings and native Wayland support.
