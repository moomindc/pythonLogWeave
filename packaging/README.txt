LogWeave
========

Merge many log files into one time-ordered, live-following, syntax-highlighted view.

Drop log files on the window and see what happened, in order, as it happens. LogWeave
works out each file's timestamp format by itself, interleaves every entry in true
chronological order, follows the files as they grow, and also reads the Windows Event Log
(a saved .evtx or a live channel).

INSTALL
-------

1. Extract the zip into a folder you will keep, for example
   %LOCALAPPDATA%\Programs  (paste that into the Explorer address bar).
   You will end up with  ...\Programs\LogWeave\LogWeave.exe
   Keep the whole folder together; don't run it from inside the zip.

2. Double-click LogWeave.exe.
   Windows may say it "protected your PC" because this build isn't signed.
   Click "More info", then "Run anyway".

3. Drag log files onto the window, or use File > Open.

UNINSTALL
---------

Quit LogWeave and delete its folder. Its index cache is in
%LOCALAPPDATA%\LogWeave and can be deleted too.

LICENCES
--------

LogWeave is MIT-licensed (LICENSE, NOTICE). It ships Qt under the LGPL;
the licence texts and the third-party manifest are in this folder and under
Help > About.
