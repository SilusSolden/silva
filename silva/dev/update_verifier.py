"""Silent update verification.

After a live update is applied, this checks that every command phrase still
matches and every script still loads. It does NOT execute any command — it
only verifies phrase matching and importability. Results go to the console
log only; Silva never speaks them unless the user asks.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from silva.commands.appointment_phrases import is_appointment_command
from silva.commands.math_phrases import is_math_command
from silva.commands.measurement_phrases import is_measurement_command
from silva.commands.registry import match_command
from silva.commands.weather_feedback import is_weather_feedback_command
from silva.commands.weather_forecast_phrases import is_weather_forecast_command
from silva.logger import log_info


@dataclass
class VerifyResult:
    name: str
    phrase: str
    ok: bool
    detail: str = ""


@dataclass
class VerifyReport:
    passed: bool
    checks_run: int
    failures: int
    output: str
    results: list[VerifyResult] = field(default_factory=list)


VERIFY_SCENARIOS: tuple[tuple[str, str], ...] = (
    ("weather_command", "what's my local weather"),
    ("weather_basic", "weather"),
    ("wikipedia", "search wikipedia for photosynthesis"),
    ("appointment_create", "schedule appointment dentist tomorrow at 2 pm"),
    ("appointment_list", "list my appointments"),
    ("math_basic", "what is 10 plus 5"),
    ("math_money", "how much can I earn at 50 dollars a day for a month"),
    ("measurement_camera", "look at this in my hand and measure it"),
    ("measurement_screen", "measure what's on my screen"),
    ("weather_forecast", "next few days weather"),
    ("weather_feedback_dispute", "that weather is not right"),
    ("weather_feedback_report", "it's storming outside"),
    ("help_phrase", "help"),
)


def _check_scenario(name: str, phrase: str) -> VerifyResult:
    try:
        if name.startswith("weather_command") or name == "weather_basic":
            m = match_command(phrase)
            ok = m is not None and m.name == "weather"
            detail = "weather registry match" if ok else "no weather match"
        elif name == "wikipedia":
            m = match_command(phrase)
            ok = m is not None and m.name == "wikipedia"
            detail = "wikipedia match" if ok else "no wikipedia match"
        elif name.startswith("appointment"):
            ok = is_appointment_command(phrase)
            detail = "appointment phrase" if ok else "appointment not detected"
        elif name.startswith("math"):
            ok = is_math_command(phrase)
            detail = "math phrase" if ok else "math not detected"
        elif name.startswith("measurement"):
            ok = is_measurement_command(phrase)
            detail = "measurement phrase" if ok else "measurement not detected"
        elif name == "weather_forecast":
            ok = is_weather_forecast_command(phrase)
            detail = "forecast phrase" if ok else "forecast not detected"
        elif name.startswith("weather_feedback"):
            ok = is_weather_feedback_command(phrase)
            detail = "weather feedback phrase" if ok else "feedback not detected"
        elif name == "help_phrase":
            from silva.commands.help_phrases import is_help_request

            ok = is_help_request(phrase)
            detail = "help phrase" if ok else "help not recognized"
        else:
            ok = False
            detail = "unknown scenario"
        return VerifyResult(name=name, phrase=phrase, ok=ok, detail=detail)
    except Exception as exc:
        return VerifyResult(name=name, phrase=phrase, ok=False, detail=str(exc))


def run_silent_verification() -> VerifyReport:
    """Run every command scenario silently. Returns a report; logs to console."""
    results = [_check_scenario(name, phrase) for name, phrase in VERIFY_SCENARIOS]
    failures = [r for r in results if not r.ok]

    lines = ["=== Silent update verification ==="]
    for item in results:
        status = "OK" if item.ok else "FAIL"
        lines.append(f"{status}  {item.name}: {item.phrase}")
        if not item.ok and item.detail:
            lines.append(f"       {item.detail}")

    passed = len(failures) == 0
    if passed:
        lines.append("All commands verified — updates working like normal.")
    else:
        lines.append(f"{len(failures)} command check(s) failed after update.")

    output = "\n".join(lines)
    log_info(output)

    return VerifyReport(
        passed=passed,
        checks_run=len(results),
        failures=len(failures),
        output=output,
        results=results,
    )


def verification_summary(report: VerifyReport) -> str:
    """Human-readable one-liner for console or optional speech."""
    if report.passed:
        return f"All {report.checks_run} commands verified after update — working like normal."
    return f"{report.failures} of {report.checks_run} command checks failed after update."
