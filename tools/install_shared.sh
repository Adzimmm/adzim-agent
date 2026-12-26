#!/bin/sh
# Puts the Agent's sounds and its menu bar timer in the suite's shared folder on this Mac:
#   ~/Library/Application Support/AI Suite Data/agent/{sounds/*.wav, agent-menubar}
# Every app of the suite looks there first (agent_alert.py, src/alert.rs), so a change made here reaches them all at the
# Agent's next run, with no app built again. Without the folder each app uses its own copy.
#   sh tools/install_shared.sh            (run it again after changing brain/sounds or menubar/AgentMenuBar.swift)
set -eu
cd "$(dirname "$0")/.."
DEST="$HOME/Library/Application Support/AI Suite Data/agent"
mkdir -p "$DEST/sounds"
cp brain/sounds/*.wav "$DEST/sounds/"
swiftc -O -target "$(uname -m)-apple-macos11" -o "$DEST/agent-menubar.new" menubar/AgentMenuBar.swift
codesign --force --sign - "$DEST/agent-menubar.new"
mv -f "$DEST/agent-menubar.new" "$DEST/agent-menubar"   # a timer that runs keeps its old file
echo "Shared Agent files in $DEST:"; ls -l "$DEST" "$DEST/sounds"
