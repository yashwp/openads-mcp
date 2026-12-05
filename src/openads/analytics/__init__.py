"""Analytics: provider-agnostic analysis over core models, one module per domain.

    summary.py     account totals and period comparison
    waste.py       wasted spend
    negatives.py   negative keyword suggestions
    harvesting.py  search terms to promote to exact keywords
    bids.py        bid optimisation toward target ACOS
    budgets.py     budget and scaling
    service.py     fetch once from the provider, run everything
    reports.py     daily, weekly, executive reports

Everything except service.py and reports.build_report is a pure function:
lists of models in, recommendations out. No I/O, so formulas test directly.
"""

from openads.analytics.reports import Report, ReportKind, build_report, render_markdown, write_report
from openads.analytics.service import analyze
from openads.analytics.thresholds import Thresholds

__all__ = ["Report", "ReportKind", "Thresholds", "analyze", "build_report", "render_markdown", "write_report"]
