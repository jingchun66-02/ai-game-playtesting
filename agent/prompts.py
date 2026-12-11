"""Model-visible play instructions and strict Responses API output formats."""

import base64
import json
from collections.abc import Sequence

from game_browser import GAME_KEYS


RECENT_ACTIONS = 16
EARLIER_NOTES = 8
NOTE_LENGTH = 240
FEEDBACK_LENGTH = 280
RATING_FIELDS = ("engagement", "functionality", "willingness_to_continue")
ACTION_FIELDS = {
    "click": ("x", "y"),
    "key": ("key",),
    "scroll": ("direction",),
    "swap": ("from_row", "from_col", "to_row", "to_col"),
}


def first_time_brief() -> str:
    return "\n".join([
        "You are playing a browser puzzle game for the first time.",
        "Learn how to play from the game as it appears on screen and read any game "
        "instructions when you would naturally seek them out. Play the current round as you normally would.",
        "Use the latest screenshot and your own play history. Choose a single visible interaction per turn. "
        "For a click, place your target on the screenshot using a scale of zero to one thousand "
        "along each axis, with the origin at the upper left.",
        "If asked for feedback, describe your own experience during this round.",
    ])


def _object(properties: dict) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _format(name: str, schema: dict) -> dict:
    return {"type": "json_schema", "name": name, "strict": True, "schema": schema}


def _integer(minimum: int, maximum: int, description: str) -> dict:
    return {"type": "integer", "minimum": minimum, "maximum": maximum, "description": description}


def _action(kind: str, **fields) -> dict:
    return _object({"kind": {"type": "string", "enum": [kind]}, **fields})


def action_format(game: str) -> dict:
    actions = [
        _action("click", x=_integer(0, 1000, "Position across the screenshot from left to right."),
                y=_integer(0, 1000, "Position down the screenshot from top to bottom.")),
        _action("key", key={"type": "string", "enum": sorted(GAME_KEYS[game])}),
        _action("scroll", direction={"type": "string", "enum": ["up", "down"]}),
    ]
    if game == "Gem Match":
        row = _integer(1, 8, "Visible grid row counted from the top.")
        col = _integer(1, 8, "Visible grid column counted from the left.")
        swap = _action("swap", from_row=row, from_col=col, to_row=row, to_col=col)
        swap["description"] = "Clicks two horizontally or vertically adjacent visible grid cells."
        actions.append(swap)
    return _format("browser_action", _object({
        "action": {"anyOf": actions},
        "note": {
            "type": ["string", "null"],
            "description": "A short observation about what you saw or learned in this play, "
                           "when worth remembering. Otherwise use null.",
        },
    }))


def rating_format() -> dict:
    properties = {
        "engagement": _integer(1, 10, "From almost no interest to sustained interest."),
        "functionality": _integer(1, 10, "From unable to play to controls and feedback working as expected."),
        "willingness_to_continue": _integer(1, 10, "From unwilling to keep playing to eager to keep playing."),
        "pros": {"type": "array", "items": {"type": "string"},
                 "description": "One to three brief positives you observed during this round."},
        "cons": {"type": "array", "items": {"type": "string"},
                 "description": "One to three brief drawbacks you observed during this round."},
    }
    return _format("play_feedback", _object(properties))


def _turn_history(history: Sequence[dict], rate: bool) -> str:
    recent = history if rate else history[-RECENT_ACTIONS:]
    events = []
    for event in recent:
        action = event["action"]
        kind = action["kind"]
        visible_action = {"kind": kind}
        visible_action.update({key: action[key] for key in ACTION_FIELDS[kind] if key in action})
        visible_event = {"action": visible_action, "feedback": event["feedback"]}
        if action.get("note"):
            visible_event["note"] = action["note"]
        events.append(visible_event)
    lines = []
    if not rate and len(history) > RECENT_ACTIONS:
        notes = [event["action"]["note"] for event in history[:-RECENT_ACTIONS] if event["action"].get("note")]
        if notes:
            lines.extend([
                "Your earlier observations from this round are below.",
                json.dumps(notes[-EARLIER_NOTES:], ensure_ascii=False),
            ])
    if events:
        lines.extend([
            "Your interactions and their outcomes are below.",
            json.dumps(events, ensure_ascii=False, separators=(",", ":")),
        ])
    return "\n".join(lines)


def turn_input(
    *, screenshot: bytes, history: Sequence[dict], rate: bool = False,
) -> list[dict]:
    if rate:
        task = (
            "Give feedback on the round you just played, using the screen and your own actions and observations. "
            "Give whole-number ratings from 1 to 10 for engagement, functionality, and willingness to continue. "
            "Keep pros and cons brief and specific to what you experienced. If you observed no concrete point "
            "for either, say so briefly."
        )
    else:
        task = "Choose the next interaction for the current screen."

    context = _turn_history(history, rate)
    return [{
        "role": "user",
        "content": [
            {"type": "input_text", "text": f"{task}\n{context}" if context else task},
            {
                "type": "input_image",
                "image_url": "data:image/png;base64," + base64.b64encode(screenshot).decode("ascii"),
                "detail": "high",
            },
        ],
    }]


def _response_object(raw: str, fields: set[str]) -> dict:
    value = json.loads(raw)
    if type(value) is not dict or value.keys() != fields:
        raise ValueError("The response fields do not match the requested format.")
    return value


def _in_range(value, minimum: int, maximum: int) -> bool:
    return type(value) is int and minimum <= value <= maximum


def parse_action(game: str, raw: str) -> dict:
    response = _response_object(raw, {"action", "note"})
    action = response["action"]
    kind = action.get("kind") if type(action) is dict else None
    if not isinstance(kind, str) or kind not in ACTION_FIELDS:
        raise ValueError("The response did not name a supported interaction.")
    fields = ACTION_FIELDS[kind]
    if action.keys() != {"kind", *fields}:
        raise ValueError("The interaction fields do not match its kind.")
    if kind == "click" and not all(_in_range(action[field], 0, 1000) for field in fields):
        raise ValueError("Click coordinates must be whole numbers from 0 to 1000.")
    if kind == "key" and (not isinstance(action["key"], str) or action["key"] not in GAME_KEYS[game]):
        raise ValueError("The key is outside the available controls.")
    if kind == "scroll" and action["direction"] not in ("up", "down"):
        raise ValueError("Scroll direction must be up or down.")
    if kind == "swap" and (
        game != "Gem Match" or not all(_in_range(action[field], 1, 8) for field in fields)
    ):
        raise ValueError("A grid interaction needs available row and column numbers.")
    # The browser checks adjacency and whether the target is currently actionable.
    note = response["note"]
    if note is not None:
        if not isinstance(note, str) or not 0 < len(note.strip()) <= NOTE_LENGTH:
            raise ValueError("A gameplay note needs to be short text or null.")
        action["note"] = note.strip()
    return action


def _short_points(value, label: str) -> list[str]:
    if not isinstance(value, list) or not 1 <= len(value) <= 3:
        raise ValueError(f"{label} needs one to three observations.")
    if any(not isinstance(point, str) or not 0 < len(point.strip()) <= FEEDBACK_LENGTH for point in value):
        raise ValueError(f"Each {label.lower()} observation must be brief text.")
    return [point.strip() for point in value]


def parse_rating(raw: str) -> dict:
    result = _response_object(raw, {*RATING_FIELDS, "pros", "cons"})
    if not all(_in_range(result[field], 1, 10) for field in RATING_FIELDS):
        raise ValueError("Ratings must be whole numbers from 1 to 10.")
    result["pros"] = _short_points(result["pros"], "Pros")
    result["cons"] = _short_points(result["cons"], "Cons")
    return result
