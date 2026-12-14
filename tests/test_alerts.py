"""Tests for the alert decision and the alert line.

Collecting the metrics needs a real machine, but the decision to alert and the
text of the alert are pure functions, and that is where a wrong alert comes
from. Those are covered here, plus the startup check for the Telegram settings.
"""

import os
import subprocess
import sys

import pytest

# app.py reads its configuration at import time, so the test values have to be
# in place before it is imported.
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")
os.environ.setdefault("TELEGRAM_CHAT_ID", "test-chat")

import app  # noqa: E402  (import after the environment is set)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run_import(tmp_path, **overrides):
    """Import app.py in a fresh interpreter with a controlled environment."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("TELEGRAM_") and not key.endswith("_THRESHOLD")
    }
    env["PYTHONPATH"] = REPO_ROOT
    env.update(overrides)

    return subprocess.run(
        [sys.executable, "-c", "import app; print('imported', app.CPU_THRESHOLD)"],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
    )


# ---------------------------------------------------------
# Threshold comparison
# ---------------------------------------------------------
@pytest.mark.parametrize(
    "value, threshold, expected",
    [
        (85, 85, True),        # exactly at the threshold: alert
        (85.0, 85, True),
        (85.1, 85, True),
        (84.9, 85, False),
        (0, 0, True),
        (100, 95, True),
        (94.999, 95, False),
        (12.345678, 85, False),
    ],
)
def test_threshold_comparison(value, threshold, expected):
    assert app.exceeds_threshold(value, threshold) is expected


def test_threshold_is_the_configured_value():
    # Nothing set in the environment: the documented defaults apply.
    assert app.CPU_THRESHOLD == 85.0
    assert app.RAM_THRESHOLD == 90.0
    assert app.DISK_THRESHOLD == 95.0


# ---------------------------------------------------------
# Alert message format
# ---------------------------------------------------------
@pytest.mark.parametrize(
    "value, expected",
    [
        (85, "85"),
        (85.0, "85"),
        (0, "0"),
        (100, "100"),
        (90.34, "90.3"),
        (12.345678, "12.3"),
    ],
)
def test_format_percent(value, expected):
    assert app.format_percent(value) == expected


@pytest.mark.parametrize(
    "label, value, expected",
    [
        ("CPU", 85, "HIGH CPU USAGE ALERT: 85%"),
        ("RAM", 90, "HIGH RAM USAGE ALERT: 90%"),
        ("DISK", 95.5, "HIGH DISK USAGE ALERT: 95.5%"),
    ],
)
def test_alert_message(label, value, expected):
    assert app.format_threshold_alert(label, value) == expected


def test_alert_message_matches_the_logged_line():
    # What the log actually says when the desktop RAM check trips.
    assert app.format_threshold_alert("RAM", 90.0) == "HIGH RAM USAGE ALERT: 90%"


# ---------------------------------------------------------
# Startup checks
# ---------------------------------------------------------
def test_starts_when_both_telegram_values_are_set(tmp_path):
    result = run_import(tmp_path, TELEGRAM_BOT_TOKEN="123:abc", TELEGRAM_CHAT_ID="555")
    assert result.returncode == 0, result.stderr
    assert "imported" in result.stdout


@pytest.mark.parametrize(
    "overrides, missing",
    [
        ({"TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": "555"}, "TELEGRAM_BOT_TOKEN"),
        ({"TELEGRAM_BOT_TOKEN": "123:abc", "TELEGRAM_CHAT_ID": ""}, "TELEGRAM_CHAT_ID"),
        ({"TELEGRAM_BOT_TOKEN": "   ", "TELEGRAM_CHAT_ID": "555"}, "TELEGRAM_BOT_TOKEN"),
        ({}, "TELEGRAM_BOT_TOKEN"),
    ],
)
def test_refuses_to_start_without_telegram_settings(tmp_path, overrides, missing):
    result = run_import(tmp_path, **overrides)
    assert result.returncode != 0
    assert "imported" not in result.stdout
    assert missing in result.stderr
    assert "Missing" in result.stderr


def test_custom_threshold_is_read_from_the_environment(tmp_path):
    result = run_import(
        tmp_path,
        TELEGRAM_BOT_TOKEN="123:abc",
        TELEGRAM_CHAT_ID="555",
        CPU_THRESHOLD="70",
    )
    assert result.returncode == 0, result.stderr
    assert "imported 70.0" in result.stdout


def test_out_of_range_threshold_is_rejected(tmp_path):
    result = run_import(
        tmp_path,
        TELEGRAM_BOT_TOKEN="123:abc",
        TELEGRAM_CHAT_ID="555",
        CPU_THRESHOLD="150",
    )
    assert result.returncode != 0
    assert "CPU_THRESHOLD" in result.stderr
