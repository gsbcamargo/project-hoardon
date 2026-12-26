# Project Hoardon changelog

## Unreleased

### Survey bag order and capped XP

If you missed a survey on the first pass, Hoardon used to put it at the end of the bag when you opened it later. That put every slot after the gap one place off. A complete second pass in bag order now corrects the rows and columns in the list and overlay. **Load latest batch** uses the same order. If you skipped slot 1, pause for ten seconds before opening the entire block again so Hoardon can tell where the new pass starts.

Checking a couple of surveys while moving could also replace a long route with just those two stops. Hoardon now keeps the unfinished route when those clues match the kinds of surveys still in the batch.

At the Surveying cap, the game still logs `collected!` for a pickup. Hoardon counts that message once, even with zero XP. We tested this with bonus slabs, inventory receipts and Mining XP in the same log.

### Survey recovery

**Load latest batch** used to drop earlier surveys if you paused for more than eight seconds. In a 50-survey run, two pauses left just 18 stops after a restart. The same log now restores all 50 in their original opening order, with the repeated clue counted once.

Before the first pickup, Hoardon can join groups opened up to a minute apart. It can also bridge longer pauses when the inventory messages account for the extra surveys. Keep the same starting position while opening them. Changing areas stops live tracking.

If you leave the area, return during the same login and click **Load latest batch** before opening, adding or collecting surveys. Hoardon can recover the previous visit from the current log. Stand still and reopen two different surveys to update your position. Logging out clears this recovery history.

### Linux map overlay

On Wayland desktops with XWayland available, Hoardon now tries X11 first. The desktop screenshot could come back blank, so the overlay reads the selected map area directly from the game window. The player arrow uses the same capture method.

Install `xdotool` and keep one Project Gorgon window visible on XWayland. Restart Hoardon once and use **Surveying → Load latest batch** to resume in the same area. If you set `GDK_BACKEND` yourself, Hoardon keeps that setting. Native Wayland supports log tracking and the route list.
