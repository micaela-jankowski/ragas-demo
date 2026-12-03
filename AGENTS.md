# Agent guidance

- Ask the user and wait for their approval before committing, pushing, merging, rebasing, or otherwise changing git history or remotes.
- Ask before installing packages or downloading anything (package managers, `curl`, `wget`, `git clone`, `npx`, and similar), including through scripts that do these things internally.
- The `.amp/plugins/approve-risky.ts` plugin enforces this for common commands; do not try to work around it. If it reports "User denied", do not retry the command another way.
