"""Run or resume the 40 independent evaluator trials."""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from dataclasses import asdict, dataclass
import fcntl
from functools import partial
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit


AGENT = Path(__file__).resolve().parent
ROOT = AGENT.parent
VERSIONS = ("original", "modified")
GAME_SLUGS = {
    "2048": "2048",
    "Gem Match": "gem-match",
    "Retroban": "retroban",
    "Water Sort": "water-sort",
}


@dataclass(frozen=True)
class Trial:
    id: str
    game: str
    build_id: str
    seed: int
    action_cap: int
    trial: int
    version: str

    def metadata(self, model: str) -> dict:
        return {**asdict(self), "model": model}


class IncompletePlay(Exception):
    """A trial that can be started again from its initial state."""


def load_plan(override_url: str | None) -> tuple[str, list[Trial], dict[str, str]]:
    plan = json.loads((AGENT / "trials.json").read_text())
    manifest = json.loads((ROOT / "build-manifest.json").read_text())
    origin = urlsplit(override_url or manifest["baseUrl"])
    if (
        origin.scheme != "http"
        or origin.hostname not in {"127.0.0.1", "localhost", "::1"}
        or origin.username is not None
        or origin.path not in {"", "/"}
        or origin.query
        or origin.fragment
    ):
        raise ValueError("The base URL must be a local HTTP origin.")

    builds = {build["id"]: build for build in manifest["builds"]}
    if len(builds) != 8 or len(manifest["builds"]) != 8:
        raise ValueError("The build manifest must contain eight distinct builds.")

    trials = [Trial(**entry) for entry in plan["trials"]]
    expected = Counter(
        (game, version, number)
        for game in GAME_SLUGS
        for version in VERSIONS
        for number in range(1, 6)
    )
    counts = Counter((trial.game, trial.version, trial.trial) for trial in trials)
    if counts != expected or len({trial.id for trial in trials}) != len(trials):
        raise ValueError("The plan must contain five unique trials for each game version.")
    urls = {}
    for trial in trials:
        build = builds.get(trial.build_id)
        prefix = f"/{GAME_SLUGS[trial.game]}/{trial.version}/"
        if (
            build is None or build["game"] != trial.game
            or not build["entryPath"].startswith(prefix)
        ):
            raise ValueError(f"Build mismatch for trial {trial.id}.")
        if type(trial.seed) is not int or type(trial.action_cap) is not int or trial.action_cap < 1:
            raise ValueError(f"Invalid seed or action cap for trial {trial.id}.")
        urls[trial.build_id] = f"{origin.scheme}://{origin.netloc}{build['entryPath']}"
    return plan["model"], trials, urls


@contextmanager
def lock_run(output: Path):
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.with_suffix(".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(f"A runner already holds {output.name}.") from None
        yield


def load_results(path: Path, trials: list[Trial], model: str) -> dict[str, dict]:
    if not path.exists():
        return {}
    expected = {trial.id: trial.metadata(model) for trial in trials}
    results = {}
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            record = json.loads(line)
            trial_id = record.get("id") if isinstance(record, dict) else None
            if (
                trial_id in results or trial_id not in expected
                or any(record.get(key) != value for key, value in expected[trial_id].items())
            ):
                raise ValueError(f"Unexpected result at {path}:{line_number}.")
            results[trial_id] = record
    return results


def save_results(path: Path, records: dict[str, dict]) -> None:
    # Atomically replace the small log so a killed run cannot leave a partial line.
    with NamedTemporaryFile(
        mode="w", dir=path.parent, prefix=f".{path.name}.", encoding="utf-8", delete=False,
    ) as handle:
        temporary = Path(handle.name)
        try:
            for record in records.values():
                handle.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def request_json(client, *, model, instructions, inputs, schema, parse, max_output_tokens):
    for _ in range(3):
        response = client.responses.create(
            model=model,
            instructions=instructions,
            input=inputs,
            text={"format": schema},
            max_output_tokens=max_output_tokens,
            store=False,
        )
        if response.status == "completed" and response.output_text:
            try:
                return parse(response.output_text)
            except ValueError:
                pass
    raise IncompletePlay(f"No usable {schema['name']} response after three requests.")


def play_trial(browser, client, trial: Trial, *, model: str, url: str) -> dict:
    from game_browser import GameBrowser
    from prompts import (
        RATING_FIELDS, action_format, first_time_brief, parse_action, parse_rating, rating_format,
        turn_input,
    )

    trace = []
    request = partial(request_json, client, model=model, instructions=first_time_brief())
    with GameBrowser(browser, game=trial.game, url=url, seed=trial.seed) as game:
        for attempt in range(1, trial.action_cap + 1):
            action = request(
                inputs=turn_input(screenshot=game.screenshot(), history=trace),
                schema=action_format(trial.game),
                parse=partial(parse_action, trial.game),
                max_output_tokens=512,
            )
            feedback = game.perform({key: value for key, value in action.items() if key != "note"})
            trace.append({
                "attempt": attempt,
                "action": action,
                "delivered": game.last_action_delivered,
                "advanced": game.last_action_advanced,
                "feedback": feedback,
            })
            stopping_reason = game.terminal_reason()
            if stopping_reason:
                break
        else:
            stopping_reason = "action_cap"

        if not game.has_played():
            raise IncompletePlay(f"{stopping_reason} reached without gameplay input.")
        rating = request(
            inputs=turn_input(screenshot=game.screenshot(), history=trace, rate=True),
            schema=rating_format(),
            parse=parse_rating,
            max_output_tokens=1200,
        )

    return {
        **trial.metadata(model),
        "action_trace": trace,
        "stopping_reason": stopping_reason,
        "ratings": {key: rating[key] for key in RATING_FIELDS},
        "pros": rating["pros"],
        "cons": rating["cons"],
    }


def drive(client, pending, records, output, model, urls, headed) -> int:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=not headed)
        try:
            for trial in pending:
                print(f"{trial.id}: starting", flush=True)
                try:
                    result = play_trial(browser, client, trial, model=model, url=urls[trial.build_id])
                except IncompletePlay as error:
                    print(f"{trial.id}: incomplete. {error}", file=sys.stderr)
                    continue
                records[trial.id] = result
                save_results(output, records)
                print(f"{trial.id}: saved ({result['stopping_reason']})", flush=True)
        finally:
            browser.close()
    remaining = sum(trial.id not in records for trial in pending)
    print(f"{len(pending) - remaining} newly completed, {remaining} still pending", flush=True)
    return int(remaining > 0)


def run_trials(trials, urls, model, output, selected, headed) -> int:
    with lock_run(output):
        records = load_results(output, trials, model)
        pending = [trial for trial in selected if trial.id not in records]
        print(f"{len(selected) - len(pending)} complete, {len(pending)} pending", flush=True)
        if not pending:
            return 0

        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("Set OPENAI_API_KEY in the local environment for live play.")
        from openai import APIError, APIStatusError, OpenAI
        from playwright.sync_api import Error as BrowserError

        try:
            with OpenAI(api_key=api_key, base_url="https://api.openai.com/v1",
                        timeout=60.0, max_retries=2) as client:
                return drive(client, pending, records, output, model, urls, headed)
        except APIStatusError as error:
            raise RuntimeError(
                f"OpenAI Responses request failed with HTTP {error.status_code} "
                f"({type(error).__name__}, request {error.request_id or 'unavailable'})."
            ) from None
        except APIError as error:
            raise RuntimeError(f"OpenAI Responses request failed ({type(error).__name__}).") from None
        except BrowserError as error:
            raise RuntimeError(f"Chromium could not complete a play. {error}") from None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", action="store_true", help="Print the trial roster without using the API")
    parser.add_argument("--base-url", help="Override the local server origin in the build manifest")
    parser.add_argument("--trial-id", action="append", help="Limit the run to these IDs (repeatable)")
    parser.add_argument("--output", type=Path, default=ROOT / "runs" / "evaluator.jsonl",
                        help="JSONL log for results and resume")
    parser.add_argument("--headed", action="store_true", help="Show the automated Chromium window")
    args = parser.parse_args()

    try:
        model, trials, urls = load_plan(args.base_url)
        requested = set(args.trial_id or [])
        unknown = requested.difference(trial.id for trial in trials)
        if unknown:
            raise ValueError(f"Unknown trial IDs: {', '.join(sorted(unknown))}")
        selected = [trial for trial in trials if not requested or trial.id in requested]
        if args.plan:
            print(json.dumps({"model": model, "trials": [asdict(trial) for trial in selected]}, indent=2))
            return 0
        return run_trials(trials, urls, model, args.output, selected, args.headed)
    except KeyboardInterrupt:
        print("Interrupted. Run the same command to resume.", file=sys.stderr)
        return 130
    except (RuntimeError, ValueError, OSError, ImportError) as error:
        print(f"Runner: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
