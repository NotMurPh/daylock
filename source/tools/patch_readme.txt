{NAME} {VERSION}
==================================================

{ABOUT}
Covers Midtown and the Hideout. Purely visual and client-side, like the normal Daylock.

This is a PRE-RELEASE for testing.

WHY AN INSTALLER?
-----------------
The finished mod is ~1.6 GB because it has to contain complete copies of the Midtown and Hideout maps,
but ~1 GB of that is identical to files you already have in your Deadlock folder. So this download only
holds the changed parts, and the installer rebuilds the full mod on your PC from your own map files.
It only reads your game files; it writes just the finished mod (next to itself, or into addons if you pick that).

INSTALL
-------
1. Extract this whole zip into a folder (any folder with ~2 GB free).
2. Double-click "Install {NAME}.bat". It finds Deadlock (any Steam library, also old "Project8Staging"
   installs; if it can't, it asks you to drag your Deadlock folder into the window), checks your map
   versions, rebuilds the mod (under a minute) and asks how to install it:
   1  Deadlock Mod Manager (recommended): it makes {ZIP}.zip next to the installer.
      With Deadlock closed: Mods Library > Add mods > Add Local Mod, pick that zip, switch it on.
   2  No mod manager: it puts the mod straight into Deadlock\game\citadel\addons\ as a free
      pakNN_dir.vpk (the addons folder must already be switched on - any mod manager does that).
Only one Daylock version can be active at a time - turn the others off first.
Afterwards you can delete the extracted folder.

UNINSTALL
---------
Disable/remove it in the mod manager, or (option 2) delete the pakNN_dir.vpk the installer named.

AFTER A DEADLOCK UPDATE
-----------------------
If Valve changes the Midtown or Hideout map, the installer says so and stops (this build only fits the
map version it was made for). An already installed copy should be disabled until an updated build is
posted. Updates that don't touch the maps don't matter.
