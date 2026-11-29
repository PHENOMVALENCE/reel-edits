"""reelpipe: a Claude-directed highlight-reel pipeline.

Raw clips land in a project's ``inbox/``. The pipeline ingests them, builds proxies and
contact sheets, analyses the music and any speech, asks Claude Code (``claude -p``) to
catalogue the footage and plan an edit decision list (EDL), validates the plan against the
beat grid, renders it with effects, motion graphics and captions, and checks the result.
"""

__version__ = "0.1.0"
