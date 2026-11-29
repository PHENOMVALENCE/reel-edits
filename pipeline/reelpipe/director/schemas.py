"""JSON schemas for the structured outputs of each director step (passed to ``--json-schema``)."""

CATALOG = {
    "type": "object",
    "properties": {
        "clips": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "shot": {"type": "string", "description": "wide, medium, close, detail, crowd, stage or pov"},
                    "subject": {"type": "string"},
                    "description": {"type": "string"},
                    "moment": {"type": "string", "description": "what part of the event this is: arrival, praise, worship, message, prayer, response, celebration, other"},
                    "quality": {"type": "integer", "minimum": 1, "maximum": 5},
                    "usable": {"type": "boolean"},
                    "issues": {"type": "array", "items": {"type": "string"}},
                    "best": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "start": {"type": "number"}, "end": {"type": "number"},
                                "label": {"type": "string"},
                                "energy": {"type": "string", "enum": ["low", "mid", "high"]},
                                "hero": {"type": "boolean"},
                            },
                            "required": ["start", "end", "label", "energy"],
                        },
                    },
                    "crop": {
                        "type": "object",
                        "properties": {"zoom": {"type": "number"}, "cx": {"type": "number"}, "cy": {"type": "number"}},
                    },
                },
                "required": ["id", "shot", "description", "moment", "quality", "usable", "best"],
            },
        }
    },
    "required": ["clips"],
}

_SHOT = {
    "type": "object",
    "properties": {
        "clip": {"type": "string"}, "src": {"type": "number"}, "beats": {"type": "number"},
        "speed": {"type": "number"}, "zoom": {"type": "number"}, "cx": {"type": "number"}, "cy": {"type": "number"},
        "fx": {"type": "array", "items": {"type": "string", "enum": ["zin", "whip", "shake", "push", "blur", "dark", "rgb", "spin"]}},
    },
    "required": ["clip", "src", "beats"],
}

_TEXT = {
    "type": "object",
    "properties": {
        "at_beat": {"type": "number"}, "stagger_beats": {"type": "number"}, "hold_beats": {"type": "number"},
        "lines": {"type": "array", "items": {"type": "object", "properties": {
            "text": {"type": "string"}, "style": {"type": "string", "enum": ["sans", "key", "italic", "small"]}},
            "required": ["text", "style"]}},
    },
    "required": ["lines"],
}

EDL = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "notes": {"type": "string"},
        "voice_lines": {"type": "array", "items": {"type": "object", "properties": {
            "id": {"type": "string"}, "source": {"type": "string"},
            "start": {"type": "number"}, "end": {"type": "number"},
            "text": {"type": "string"}, "window_text": {"type": "string"},
            "emphasis": {"type": "array", "items": {"type": "string"}}},
            "required": ["id", "source", "start", "end", "text"]}},
        "sections": {"type": "array", "items": {"type": "object", "properties": {
            "kind": {"type": "string", "enum": ["montage", "voice", "title", "showcase", "end"]},
            "bars": {"type": "integer", "minimum": 1},
            "voice": {"type": "string"},
            "flash_words": {"type": "array", "items": {"type": "string"}},
            "text": {"type": "array", "items": _TEXT},
            "shots": {"type": "array", "items": _SHOT}},
            "required": ["kind", "bars", "shots"]}},
    },
    "required": ["title", "notes", "voice_lines", "sections"],
}

REVIEW = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["ship", "revise"]},
        "issues": {"type": "array", "items": {"type": "object", "properties": {
            "time": {"type": "number"}, "problem": {"type": "string"}, "fix": {"type": "string"}},
            "required": ["problem", "fix"]}},
        "plan": EDL,
    },
    "required": ["verdict", "issues"],
}
