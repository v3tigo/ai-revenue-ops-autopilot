"""ai-revenue-ops-autopilot: end-to-end revenue-operations automation.

Working prototype on sample data. Standard library only, offline,
no API keys. Drafts and decisions only -- it sends nothing.
"""

from .pipeline import PipelineReport, run_pipeline

__all__ = ["PipelineReport", "run_pipeline"]
__version__ = "0.1.0"
