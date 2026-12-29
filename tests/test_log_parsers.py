from __future__ import annotations

import ast
import importlib
import importlib.util
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

log_parsers = importlib.import_module("lib.harbor_tasks.log_parsers")
task_files = importlib.import_module("lib.harbor_tasks.task_files")


def _run_standalone_grade(parser_name: str, config: dict, test_log: str) -> dict:
    """Write and import the generated standalone Harbor grader for parser_name."""
    source = task_files.grader_source(parser_name)
    with tempfile.TemporaryDirectory() as tmpdir:
        grade_path = Path(tmpdir) / f"grade_{parser_name}.py"
        grade_path.write_text(source, encoding="utf-8")
        spec = importlib.util.spec_from_file_location(f"_grade_{parser_name}", grade_path)
        assert spec is not None
        assert spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.grade(config, test_log)


def test_parse_java_mvn_crashed_or_oom_is_not_passed():
    log = "[INFO] Running com.example.CriticalTest\nKilled\n"
    parsed = log_parsers.parse_java_mvn(log)
    assert parsed.get("com.example.CriticalTest") in (
        log_parsers.TestStatus.ERROR,
        log_parsers.TestStatus.FAILED,
    )

    report = _run_standalone_grade(
        "parse_java_mvn",
        {"FAIL_TO_PASS": ["com.example.CriticalTest"], "PASS_TO_PASS": []},
        log,
    )
    assert report["resolved"] is False


def test_parse_java_mvn_truncated_run_without_summary_is_not_passed():
    log = "[INFO] Running com.example.CriticalTest\njava.lang.OutOfMemoryError: Java heap space\n"
    parsed = log_parsers.parse_java_mvn(log)
    assert parsed.get("com.example.CriticalTest") in (
        log_parsers.TestStatus.ERROR,
        log_parsers.TestStatus.FAILED,
    )


def test_parse_java_mvn_passing_surefire_still_resolves():
    log = (
        "[INFO] Running com.example.PassingTest\n"
        "[INFO] Tests run: 2, Failures: 0, Errors: 0, Skipped: 0, Time elapsed: 0.12 s - in com.example.PassingTest\n"
        "[INFO] BUILD SUCCESS\n"
    )
    parsed = log_parsers.parse_java_mvn(log)
    assert parsed["com.example.PassingTest"] == log_parsers.TestStatus.PASSED

    report = _run_standalone_grade(
        "parse_java_mvn",
        {"FAIL_TO_PASS": ["com.example.PassingTest"], "PASS_TO_PASS": []},
        log,
    )
    assert report["resolved"] is True


def test_parse_java_mvn_gradle_build_successful_still_resolves():
    log = "com.example.GradleSuiteTest\nBUILD SUCCESSFUL in 2s\n"
    parsed = log_parsers.parse_java_mvn(log)
    assert parsed["com.example.GradleSuiteTest"] == log_parsers.TestStatus.PASSED


def test_parse_log_maven_failure_not_overwritten_by_later_success():
    log = (
        "[INFO] Running com.example.FlakyTest\n"
        "[INFO] BUILD FAILURE\n"
        "[INFO] Running com.example.FlakyTest\n"
        "[INFO] BUILD SUCCESS\n"
    )
    parsed = log_parsers.parse_log_maven(log)
    assert parsed["com.example.FlakyTest"] == log_parsers.TestStatus.FAILED

    failed_names = log_parsers._names_failed_on_any_line(log, log_parsers.parse_log_maven)
    assert "com.example.FlakyTest" in failed_names
    assert "---NO TEST NAME FOUND YET---" not in failed_names

    report = _run_standalone_grade(
        "parse_log_maven",
        {"FAIL_TO_PASS": ["com.example.FlakyTest"], "PASS_TO_PASS": []},
        log,
    )
    assert report["resolved"] is False


def test_parse_java_mvn_failure_not_overwritten_by_later_success():
    log = (
        "[INFO] Running com.example.FlakyTest\n"
        "[INFO] BUILD FAILURE\n"
        "[INFO] Running com.example.FlakyTest\n"
        "[INFO] BUILD SUCCESS\n"
    )
    parsed = log_parsers.parse_java_mvn(log)
    assert parsed["com.example.FlakyTest"] == log_parsers.TestStatus.FAILED

    report = _run_standalone_grade(
        "parse_java_mvn",
        {"FAIL_TO_PASS": ["com.example.FlakyTest"], "PASS_TO_PASS": []},
        log,
    )
    assert report["resolved"] is False


def test_multiline_junit_and_phpunit_preserve_failure_precedence():
    junit_log = (
        '<testcase classname="pkg.Suite" name="testOne">\n'
        '  <failure message="boom"/>\n'
        "</testcase>\n"
        '<testcase classname="pkg.Suite" name="testOne"/>\n'
    )
    assert (
        log_parsers.parse_log_junit(junit_log)["pkg.Suite testOne"]
        == log_parsers.TestStatus.FAILED
    )
    junit_report = _run_standalone_grade(
        "parse_log_junit",
        {"FAIL_TO_PASS": ["pkg.Suite testOne"], "PASS_TO_PASS": []},
        junit_log,
    )
    assert junit_report["resolved"] is False

    phpunit_log = (
        "MySuite (MyNamespace\\MySuite)\n"
        " ✘ It works\n"
        "MySuite (MyNamespace\\MySuite)\n"
        " ✔ It works\n"
    )
    assert (
        log_parsers.parse_log_phpunit(phpunit_log)["MySuite > It works"]
        == log_parsers.TestStatus.FAILED
    )
    phpunit_report = _run_standalone_grade(
        "parse_log_phpunit",
        {"FAIL_TO_PASS": ["MySuite > It works"], "PASS_TO_PASS": []},
        phpunit_log,
    )
    assert phpunit_report["resolved"] is False


def test_single_line_parsers_preserve_failure_precedence():
    pytest_log = "FAILED tests/test_a.py::test_x\nPASSED tests/test_a.py::test_x\n"
    assert (
        log_parsers.parse_log_pytest(pytest_log)["tests/test_a.py::test_x"]
        == log_parsers.TestStatus.FAILED
    )

    gotest_log = "--- FAIL: TestFoo (0.01s)\n--- PASS: TestFoo (0.01s)\n"
    assert log_parsers.parse_log_gotest(gotest_log)["TestFoo"] == log_parsers.TestStatus.FAILED


def test_all_parsers_generate_valid_standalone_graders():
    source = (REPO_ROOT / "lib" / "harbor_tasks" / "log_parsers.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    parser_names = [
        node.name
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name.startswith("parse_")
    ]
    assert len(parser_names) >= 30
    for name in parser_names:
        report = _run_standalone_grade(
            name, {"FAIL_TO_PASS": ["dummy_test"], "PASS_TO_PASS": []}, ""
        )
        assert report["log_parser"] == name
        assert report["resolved"] is False
