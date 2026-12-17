"""Unit tests for the doctor environment probe."""

from jlc_dfm_agent.doctor import ToolCheck, run_doctor


def test_run_doctor_returns_expected_tools() -> None:
    checks = run_doctor()
    names = {c.name for c in checks}
    assert "Python" in names
    assert "JLCEDA Pro CLI" in names
    assert "Git" in names
    assert all(isinstance(c, ToolCheck) for c in checks)


def test_python_check_passes() -> None:
    checks = {c.name: c for c in run_doctor()}
    assert checks["Python"].ok is True
    assert checks["Python"].required is True
