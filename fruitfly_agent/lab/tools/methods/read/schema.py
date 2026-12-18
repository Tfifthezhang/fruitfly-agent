"""Selectors for one observation. Validate before opening the source."""
import math
from fruitfly_agent.core.errors import Result
from fruitfly_agent.core.tool_runtime.schema import validate_tool_arguments


READ_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "path": {"type": "string", "description": "File path (relative or absolute) or registered read-only resource:// reference"},
        "character_offset": {"type": "integer", "description": "Zero-based character offset; use with character_limit instead of line offset/limit"},
        "character_limit": {"type": "integer", "description": "Maximum source characters (1–24000; default 12000)"},
        "view": {"type": "string", "enum": ["auto", "native", "preview", "metadata", "resource"]},
        "region": {"type": "array", "items": {"type": "integer"}, "description": "[x,y,width,height] pixels"},
        "start": {"type": "number", "description": "Interval start in seconds, inclusive"},
        "end": {"type": "number", "description": "Interval end in seconds, exclusive"},
        "fps": {"type": "number", "description": "Video sample rate, maximum 8 samples"},
        "offset": {
            "type": "integer",
            "description": "Line number to start reading from (1-indexed)",
        },
        "limit": {"type": "integer", "description": "Maximum number of lines to read"},
    },
    "additionalProperties": False,
    "required": ["path"],
}


def validate(args):
    checked = validate_tool_arguments(READ_SCHEMA, args)
    if not checked.is_ok:
        return checked
    if not isinstance(args.get("path"), str) or not args["path"] or None in args.values():
        return Result.failure("read requires a nonempty path and non-null arguments")
    keys = set(args) - {"path"}
    for key in keys & {"offset", "limit", "character_offset", "character_limit"}:
        minimum = 0 if key == "character_offset" else 1
        if type(args[key]) is not int or args[key] < minimum or (key == "character_limit" and args[key] > 24000):
            return Result.failure(f"invalid pagination argument {key}")
    view = args.get("view", "auto")
    if view in ("auto", "native", "preview"):
        keys.discard("view")
    if view in ("native", "preview") and keys & {"offset", "limit", "character_offset", "character_limit"}:
        return Result.failure("media views cannot use text pagination")
    if view == "native" and "fps" in keys:
        return Result.failure("fps requires preview")
    groups = ({"offset", "limit"}, {"character_offset", "character_limit"}, {"view"},
              {"start", "end", "fps"}, {"region"})
    if sum(bool(keys & group) for group in groups) > 1:
        return Result.failure("choose a single view or selector group")
    if "region" in keys:
        values = args["region"]
        if any(type(n) is not int or n < 0 for n in values):
            return Result.failure("coordinates must be nonnegative integers")
        if len(values) != 4 or min(values[2:]) < 1:
            return Result.failure("region requires [x,y,width,height] and positive dimensions")
    times = keys & {"start", "end", "fps"}
    if times:
        if not {"start", "end"} <= keys or any(type(args[k]) not in (int, float) or
                not 0 <= args[k] <= 1e9 or not math.isfinite(args[k]) for k in times):
            return Result.failure("choose finite nonnegative start and end seconds")
        span = args["end"] - args["start"]
        if not 0 < span <= 60:
            return Result.failure("select an interval of up to 60 seconds")
        if "fps" in args and not 0 < span * args["fps"] <= 8:
            return Result.failure("choose a positive fps yielding at most 8 frames")
    return checked
