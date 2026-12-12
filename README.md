# AI playtesting of four browser games

This repository contains four original/modified game pairs, a screenshot-based AI evaluator, and the A/B ratings from AI and human playtests. The evaluator ran five independent trials per game version, producing **40 AI plays and 120 ratings**. Six human participants played both versions of each game, producing **48 human plays and 144 ratings**.

| Game | Modified version | Source |
| --- | --- | --- |
| Water Sort | Adds a yellow outline around the selected tube. | [Water Sort](games/water-sort/) |
| Gem Match | Raises the starting move allowance from 20 to 30. | [Gem Match](games/gem-match/) |
| 2048 | Explains directional slides and illustrates a merge with two equal tiles. | [2048](games/2048/) |
| Retroban | Brightens empty goal markers. | [Retroban](games/retroban/) |

Each game folder contains `original/` and `modified/`. The [source manifest](games/upstream-revisions.json) lists the original repositories, pinned revisions, and patches. [Reconstruction notes](games/UPSTREAM.md) explain how to rebuild each pair.

## Recorded scores

Each play produced three integer ratings from 1 to 10 for engagement, functionality, and willingness to continue. The total is their sum out of 30.

- [AI scores](scores/ai-scores.csv) cover Trial 1 through Trial 5 for each game and version. Match `Trial ID` to `id` in the [trial configuration](agent/trials.json) to find the build, starting seed, and attempt cap.
- [Human scores](scores/human-scores.csv) cover both versions of every game for each anonymous participant (P01–P06). `Play order` is 1 or 2. `First version` identifies the version played first for that game.

## Reproduce the report tables

For each game, average each rating and the total separately by version and group. Calculate the change as modified minus original. For humans, pair the two plays by participant before averaging the differences. For the play-order analysis, group those paired total changes by `First version` (three people per group). Round only the final values. The report uses mean willingness to continue as its measure of version preference.

<details>
<summary>Recalculate both tables from the CSVs with Python 3</summary>

Run this from the repository root. It uses the Python standard library and requires no API key, browser, or game server.

~~~sh
python3 - <<'PY'
import csv
from statistics import mean

def load(group):
    with open(f"scores/{group}-scores.csv", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        fields = {k.lower(): v for k, v in r.items()}
        scores = [int(fields[k]) for k in ("engagement", "functionality", "willingness to continue")]
        r["scores"] = scores + [sum(scores)]
    return rows

def paired_plays(rows, game, key):
    pairs = {}
    for r in rows:
        if r["Game"] == game:
            pairs.setdefault(r[key], {})[r["Version"]] = r
    return [(p["Original"], p["Modified"]) for p in pairs.values()]

ai, human = load("ai"), load("human")
for game in ("Water Sort", "Gem Match", "2048", "Retroban"):
    print(game)
    trials = paired_plays(ai, game, "Trial")
    people = paired_plays(human, game, "Participant ID")
    for group, pairs in (("AI", trials), ("Human", people)):
        print(f"{group:20}  Original  Modified  Change")
        for i, label in enumerate(("Engagement", "Functionality", "Willingness", "Total /30")):
            original = [o["scores"][i] for o, m in pairs]
            modified = [m["scores"][i] for o, m in pairs]
            delta = mean(m - o for m, o in zip(modified, original))
            print(f"  {label:18} {mean(original):9.2f} {mean(modified):9.2f} {delta:7.2f}")
    for first in ("Original", "Modified"):
        changes = [m["scores"][3] - o["scores"][3] for o, m in people if o["First version"] == first]
        print(f"  {first} first (n={len(changes)}), total change {mean(changes):+.2f}")
PY
~~~

</details>

## Start the games locally

From the repository root, run the following command and leave the terminal open. Human playtests need only Python 3 and a browser.

~~~sh
python3 -m http.server 8765 --bind 127.0.0.1 --directory games
~~~

Append each `entryPath` in the [build manifest](build-manifest.json) to `http://127.0.0.1:8765`. For example, open `http://127.0.0.1:8765/2048/original/index.html` for the original 2048 game.

## Reproduce the human playtests

1. Recruit six people other than the experimenter who have never played either study version of any of the four games. Assign each person a stable anonymous ID from P01 to P06.
2. For each game, shuffle the six IDs independently. Assign the first three to play the original first and the other three to play the modified version first. Each person plays both versions of all four games.
3. **Start each play in a fresh browser session.** Both versions share the same local origin, so a saved 2048 board can carry over. For example, close all private windows from the previous play before opening a new private window. A new tab in the same session can share saved data.
4. Collect the three ratings immediately after each play, before opening the next version. Use the [human scores CSV](scores/human-scores.csv) as a template and save new data separately. Record the ID, game, version, play order, first version, and ratings. Keep names out of the repository.
5. Check for 48 rows, eight per participant, with three original-first and three modified-first participants per game.

## Reproduce the AI trials

The evaluator ran independently of game development. It received no source code or descriptions of the changes. The [Python runner](agent/run.py) used Playwright to control Chromium and the OpenAI Responses API to query `gpt-5.4-mini-2026-03-17`. See [exact gameplay and scoring prompts](agent/prompts.py) for the instructions, rating scales, and response schemas.

Each trial starts with a fresh browser context and no history or ratings from other trials. Corresponding original and modified trials share a starting seed. On each turn, the model uses a screenshot and its recent play history to choose a single [browser action](agent/game_browser.py). A trial stops when the round ends or it reaches its attempt cap (35 for Water Sort, 120 for Gem Match, 32 for 2048, and 45 for Retroban). The evaluator then reviews the full action history for that trial and gives the three ratings and brief pros and cons.

### Setup and offline check

The study used Python 3.14.5 on macOS. Live runs require macOS because the [screenshot helper](agent/screenshot.py) uses `/usr/bin/sips` to resize each 1,024 × 930 screenshot to 1,000 × 1,000 pixels. In a second terminal at the repository root, install the pinned dependencies and inspect the 40 planned trials.

~~~sh
python3 -m venv .venv
.venv/bin/python -m pip install -r agent/requirements.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python agent/run.py --plan
~~~

### Run one trial or the full experiment

Live runs make billable API requests. If `OPENAI_API_KEY` is unset, run the following line in Bash or Zsh, paste the key at the hidden prompt, and press Return. Keep the key out of source files and commits.

~~~sh
printf 'Enter API key (hidden) ' && IFS= read -rs OPENAI_API_KEY && export OPENAI_API_KEY
~~~

With the local game server running, try a single Water Sort trial.

~~~sh
.venv/bin/python agent/run.py --trial-id evaluator-q7m2v9-01
~~~

To run all remaining trials, use the following command.

~~~sh
.venv/bin/python agent/run.py
~~~

The runner saves completed trials, actions, ratings, pros, and cons in `runs/evaluator.jsonl`. Repeating the command skips completed trial IDs. Use a new output path such as `--output runs/repeat.jsonl` to start a separate run. Model decisions and scores can vary even with the same starting seed.
