# Game sources

Each game has its own `original/` and `modified/` source tree. [Upstream revisions](upstream-revisions.json) records the repositories, assignment play URLs, pinned commits, and experiment patches. Each source tree retains its upstream license notice.

To reconstruct a pair, export the listed upstream commit with `git archive`, using the `archivePaths` entries where specified. Copy that export into the two build directories. Apply the game's experiment patch to the modified directory with `git apply <absolute-patch-path>` from that directory.

Apply [the Water Sort analytics patch](patches/water-sort-disable-analytics.patch) to both Water Sort directories to disable the upstream analytics endpoint. The build runner blocked third-party requests during the experiment. The Retroban directories omit the upstream `_bin/deploy.sh` publishing helper. Both packaging changes apply equally to the original and modified builds.
