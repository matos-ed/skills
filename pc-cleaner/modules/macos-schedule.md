# macOS — monthly schedule

Use `launchd`. It runs with the assistant closed and, if the Mac was off at the due time, runs on the next wake. A session-bound scheduler does not: it dies with the session and expires after about 30 days, so it cannot be monthly.

Creating the agent writes files to the user's machine and makes deletions run unattended. **Ask first**, and show the script and the plist before installing.

The scheduled run is tier A only (`scripts/macos-clean.sh --apply`). It writes a size report for tiers B and C to the log and deletes none of them.

## Install

1. Copy the script somewhere stable and make it executable:

   ```bash
   mkdir -p ~/bin
   cp <skills-dir>/pc-cleaner/scripts/macos-clean.sh ~/bin/pc-cleaner.sh
   chmod +x ~/bin/pc-cleaner.sh
   ```

2. Write `~/Library/LaunchAgents/com.pc-cleaner.monthly.plist` (replace `<USER>`; use an off-peak minute, not :00):

   ```xml
   <?xml version="1.0" encoding="UTF-8"?>
   <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
   <plist version="1.0">
   <dict>
     <key>Label</key>
     <string>com.pc-cleaner.monthly</string>
     <key>ProgramArguments</key>
     <array>
       <string>/bin/bash</string>
       <string>/Users/<USER>/bin/pc-cleaner.sh</string>
       <string>--apply</string>
     </array>
     <key>StartCalendarInterval</key>
     <dict>
       <key>Day</key><integer>1</integer>
       <key>Hour</key><integer>9</integer>
       <key>Minute</key><integer>7</integer>
     </dict>
     <key>StandardOutPath</key>
     <string>/Users/<USER>/pc-cleaner.launchd.out</string>
     <key>StandardErrorPath</key>
     <string>/Users/<USER>/pc-cleaner.launchd.err</string>
   </dict>
   </plist>
   ```

3. Load it and check:

   ```bash
   launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.pc-cleaner.monthly.plist
   launchctl print gui/$(id -u)/com.pc-cleaner.monthly | head
   ```

4. Test once without waiting for the date: `launchctl kickstart gui/$(id -u)/com.pc-cleaner.monthly`, then read `~/pc-cleaner.log`.

## Change or remove

- Edit the plist, then `launchctl bootout gui/$(id -u)/com.pc-cleaner.monthly` and `bootstrap` again.
- Remove: `bootout`, then delete the plist and `~/bin/pc-cleaner.sh`.

## Notes

- The job needs the Docker daemon to be up for the Docker steps; the script skips them quietly if it does not answer in 20 s. It never restarts Docker.
- To make the scheduled run more conservative, set `PC_CLEANER_DOCKER_AGE_HOURS` in the plist's `EnvironmentVariables`.
