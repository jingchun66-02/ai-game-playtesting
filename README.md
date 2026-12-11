# AI playtesting of four browser games

This repository contains four original/modified game pairs, the screenshot-based evaluator, and its recorded A/B ratings. Five independent trials per version produced **40 plays and 120 ratings**. The published score table covers the AI evaluator.

| Game | Modified version | Source |
| --- | --- | --- |
| Water Sort | Adds a yellow outline around the selected tube. | [Water Sort](games/water-sort/) |
| Gem Match | Raises the starting move allowance from 20 to 30. | [Gem Match](games/gem-match/) |
| 2048 | Explains directional slides and illustrates a merge with two equal tiles. | [2048](games/2048/) |
| Retroban | Brightens empty goal markers. | [Retroban](games/retroban/) |

Each game folder contains `original/` and `modified/`. The [upstream revision notes](games/UPSTREAM.md) identify the source commits, licenses, and patches.

## Recorded scores

[AI scores](scores/ai-scores.csv) contains one row per game, version and trial. Trial 1 through Trial 5 each have integer ratings for engagement, functionality, and willingness to continue (1–10 each). The [trial configuration](agent/trials.json) maps each trial ID to its build, starting seed, and attempt cap. Corresponding original and modified trials share a starting seed.

## Reproduce the evaluator

The experiment ran on macOS with Python 3.14.5, Playwright Chromium and the OpenAI Responses API model `gpt-5.4-mini-2026-03-17`. From the repository root, install the pinned dependencies and start the game server:

~~~sh
python3 -m venv .venv
.venv/bin/python -m pip install -r agent/requirements.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python -m http.server 8765 --bind 127.0.0.1 --directory games
~~~

In a second terminal at the same location, inspect the roster offline:

~~~sh
.venv/bin/python agent/run.py --plan
~~~

For live play, set `OPENAI_API_KEY` in your local environment. In bash or zsh, this reads the key with terminal echo disabled:

~~~sh
read -rs OPENAI_API_KEY
export OPENAI_API_KEY
.venv/bin/python agent/run.py
~~~

To run one trial, pass an ID from the score table with `--trial-id`. Rerun the same command to resume. New plays are recorded under `runs/`. Replaying a seed fixes the starting board or level; model decisions and resulting scores may vary.

Each trial starts with a clean browser context and fresh model history. The evaluator sees the game UI and its own recent inputs. The runner captures a 1,024 × 930 viewport and uses macOS `sips` to resize each PNG to 1,000 × 1,000 for action and rating requests. The model chooses a keyboard, click, scroll or supported swap action. The round ends at a game-specific terminal condition or a fixed attempt cap (32 for 2048, 35 for Water Sort, 45 for Retroban, 120 for Gem Match). After gameplay, the model returns the three ratings plus short pros and cons. [Exact evaluator prompts and output schemas](agent/prompts.py) · [Browser controls](agent/game_browser.py) · [Runner](agent/run.py)
