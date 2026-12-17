"""Benchmark applications, each as a correct and as a defective build."""
from bugpilot_evals.apps.base import App
from bugpilot_evals.apps.staff import Staff

APPS: dict[str, type[App]] = {app.name: app for app in (Staff,)}

__all__ = ["APPS", "App", "Staff"]
