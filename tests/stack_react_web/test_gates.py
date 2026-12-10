"""Tests for `bull.Modules.stack_react_web.react_web.gates`.

`gates.py` runs as a script (`python gates.py <step> ...`) in a temporary part folder, with the
`BULL_*` environment set and PATH holding only fake `node`, `npm` and `npx` executables. Each
fake appends one JSON line (tool, argv, cwd, environment) to `calls.jsonl`, prints canned output
(`<tool>.out`) and exits with a canned code (`<tool>.rc`); no real node, npm, Playwright or
network is used. `npx` is called as `npx --no-install <tool> ...`; the fake files for it are
named after `<tool>` (`tsc`, `vitest`, `eslint`, `vite`, `playwright`).

Choices where the spec is open (the code must match these):
- Exit codes: a failing step exits non-zero (1); `preflight` exits 2 when it cannot continue.
  `bull-fail:` lines go to stdout; messages and fixes go to stdout or stderr.
- Node's version comes from `node --version` (`v20.11.0`).
- `tsc` runs as `--noEmit -p .` from the part root; an error line `src/a.ts(3,5): error TS...`
  becomes `bull-fail: tsc src/a.ts:3`.
- Vitest: `run` is the first argument after `vitest`; the whole run adds `--coverage...`
  arguments, an `--exclude` argument naming `journey`, and the strings `{results}/junit.xml` and
  `{results}/coverage` appear in the arguments (reporter `junit` and `json`). A scoped or fast
  run passes the folder `<test_dir>/<module>`. The fast run passes no `--coverage` argument.
- Rerun: ids are `<file>::<name>`; Vitest gets each file as an argument and `-t <pattern>` where
  the pattern contains each failed name.
- ESLint is run with `--format json` and `--max-warnings 0`, `--config <file>`; its stdout is the
  JSON array of `{filePath, messages: [{line, ...}]}`; a finding becomes `bull-fail: lint
  <part-root-relative file>:<line>`. The targets are `<source_dir>/Modules/<module>` and
  `<test_dir>/<module>`.
- Journeys: `vite build`, then `playwright test` with `tests/journey` (the test folder's
  `journey`), `--project=chromium`, `--trace=retain-on-failure`, and `{results}/playwright` in
  its arguments. The consumed service's URL (`BULL_URL_<PART>`) is handed to Vite and Playwright
  as the environment variable `BULL_API_URL`.
- dev: `npx --no-install vite` with `VITE_BULL_MOCKS=1` in the environment.
- setup checks `package.json`, `tsconfig.json` (`"strict": true`), `vite.config.ts` and these
  devDependencies: typescript, vite, vitest, @vitest/coverage-v8, @testing-library/react,
  jsdom, eslint, typescript-eslint, eslint-plugin-react-hooks, @playwright/test,
  openapi-typescript, openapi-fetch.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

import bull.Modules.stack_react_web as pkg

_STACK_DIR = Path(pkg.__file__).parent / "react_web"
_GATES = _STACK_DIR / "gates.py"

_FAKE = """#!{python}
import json, os, sys
from pathlib import Path

fake = Path(os.environ["FAKE_DIR"])
tool = Path(sys.argv[0]).name
argv = sys.argv[1:]
name = tool
if tool == "npx":
    rest = [a for a in argv if a != "--no-install"]
    name = rest[0] if rest else "npx"
with (fake / "calls.jsonl").open("a") as log:
    log.write(json.dumps({{"tool": tool, "name": name, "argv": argv, "cwd": os.getcwd(),
                          "env": dict(os.environ)}}) + "\\n")
if tool == "node" and argv[:1] == ["--version"]:
    print((fake / "node.version").read_text().strip() if (fake / "node.version").exists()
          else "v20.11.0")
    sys.exit(0)
out = fake / (name + ".out")
if out.exists():
    sys.stdout.write(out.read_text())
rc = fake / (name + ".rc")
sys.exit(int(rc.read_text()) if rc.exists() else 0)
"""

_DEV_DEPS = [
    "typescript",
    "vite",
    "vitest",
    "@vitest/coverage-v8",
    "@testing-library/react",
    "jsdom",
    "eslint",
    "typescript-eslint",
    "eslint-plugin-react-hooks",
    "@playwright/test",
    "openapi-typescript",
    "openapi-fetch",
]


class Call:
    def __init__(self, raw: dict[str, Any]) -> None:
        self.tool: str = raw["tool"]
        self.name: str = raw["name"]
        self.argv: list[str] = raw["argv"]
        self.cwd: str = raw["cwd"]
        self.env: dict[str, str] = raw["env"]

    @property
    def tool_args(self) -> list[str]:
        """The arguments after the tool's name (npx: after `--no-install <tool>`)."""
        if self.tool != "npx":
            return self.argv
        rest = [a for a in self.argv if a != "--no-install"]
        return rest[1:]

    @property
    def joined(self) -> str:
        return " ".join(self.argv)


class Result:
    def __init__(self, proc: subprocess.CompletedProcess[str]) -> None:
        self.code = proc.returncode
        self.out = proc.stdout
        self.err = proc.stderr

    @property
    def text(self) -> str:
        return self.out + self.err

    @property
    def fails(self) -> list[str]:
        return [
            line[len("bull-fail:") :].strip()
            for line in self.out.splitlines()
            if line.startswith("bull-fail:")
        ]


class App:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.part = self.root / "part"
        self.part.mkdir()
        self.results = self.root / "results"
        self.results.mkdir()
        self.fake = self.root / "fake"
        self.fake.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.extra_env: dict[str, str] = {}
        self.scope = ""
        for tool in ("node", "npm", "npx"):
            self.install(tool)

    def install(self, tool: str) -> None:
        path = self.bin / tool
        path.write_text(_FAKE.format(python=sys.executable))
        path.chmod(0o755)

    def uninstall(self, tool: str) -> None:
        (self.bin / tool).unlink()

    def canned(self, name: str, out: str = "", rc: int = 0) -> None:
        (self.fake / f"{name}.out").write_text(out)
        (self.fake / f"{name}.rc").write_text(str(rc))

    def write(self, rel: str, text: str = "") -> Path:
        path = self.part / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def project(self) -> None:
        """A part folder that passes `setup` and has installed modules."""
        self.write(
            "package.json",
            json.dumps(
                {"name": "demo", "devDependencies": dict.fromkeys(_DEV_DEPS, "^1.0.0")}
            ),
        )
        self.write("package-lock.json", "{}")
        self.write("tsconfig.json", json.dumps({"compilerOptions": {"strict": True}}))
        self.write("vite.config.ts", "export default {};\n")
        (self.part / "node_modules").mkdir(exist_ok=True)
        old = time.time() - 1000
        os.utime(self.part / "package-lock.json", (old, old))
        (self.part / "src" / "Modules" / "counter").mkdir(parents=True, exist_ok=True)
        (self.part / "tests" / "counter").mkdir(parents=True, exist_ok=True)

    def run(self, *args: str) -> Result:
        env = {
            "PATH": str(self.bin),
            "FAKE_DIR": str(self.fake),
            "BULL_PART": "web",
            "BULL_PART_ROOT": str(self.part),
            "BULL_APP_ROOT": str(self.part),
            "BULL_RESULTS": str(self.results),
            "BULL_STACK_DIR": str(_STACK_DIR),
            "BULL_ADOPT_MODE": "0",
            "BULL_SCOPE_MODULE": self.scope,
            "BULL_SETTINGS": json.dumps({"source_dir": "src", "test_dir": "tests"}),
            "HOME": str(self.root),
            **self.extra_env,
        }
        proc = subprocess.run(
            [sys.executable, str(_GATES), *args],
            check=False,
            cwd=self.part,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        return Result(proc)

    def calls(self, name: str | None = None) -> list[Call]:
        path = self.fake / "calls.jsonl"
        if not path.exists():
            return []
        found = [Call(json.loads(line)) for line in path.read_text().splitlines()]
        return [c for c in found if name is None or c.name == name]


@pytest.fixture
def app(tmp_path: Path) -> App:
    return App(tmp_path)


def _has_flag(call: Call, flag: str, value: str) -> bool:
    argv = call.argv
    if f"{flag}={value}" in argv:
        return True
    return any(a == flag and argv[i + 1] == value for i, a in enumerate(argv[:-1]))


# --- preflight -----------------------------------------------------------------------------


def test_preflight_passes_when_node_is_current_and_modules_are_installed(
    app: App,
) -> None:
    app.project()
    result = app.run("preflight")
    assert result.code == 0
    assert app.calls("ci") == [] and not [
        c for c in app.calls("npm") if c.argv[:1] == ["ci"]
    ]


def test_preflight_without_node_exits_2_with_the_fix(app: App) -> None:
    app.project()
    app.uninstall("node")
    result = app.run("preflight")
    assert result.code == 2
    assert "node" in result.text.lower()
    assert "nodejs.org" in result.text


def test_preflight_without_npm_exits_2_with_the_fix(app: App) -> None:
    app.project()
    app.uninstall("npm")
    result = app.run("preflight")
    assert result.code == 2
    assert "npm" in result.text.lower()


@pytest.mark.parametrize("version", ["v18.19.1", "v19.9.0", "v16.0.0"])
def test_preflight_rejects_node_older_than_20(app: App, version: str) -> None:
    app.project()
    (app.fake / "node.version").write_text(version + "\n")
    result = app.run("preflight")
    assert result.code == 2
    assert "20" in result.text


@pytest.mark.parametrize("version", ["v20.0.0", "v22.3.1"])
def test_preflight_accepts_node_20_and_later(app: App, version: str) -> None:
    app.project()
    (app.fake / "node.version").write_text(version + "\n")
    assert app.run("preflight").code == 0


def test_preflight_runs_npm_ci_when_node_modules_is_missing(app: App) -> None:
    app.project()
    (app.part / "node_modules").rmdir()
    result = app.run("preflight")
    assert result.code == 0
    ci = [c for c in app.calls("npm") if c.argv[:1] == ["ci"]]
    assert len(ci) == 1
    assert Path(ci[0].cwd).resolve() == app.part


def test_preflight_runs_npm_ci_when_the_lock_file_is_newer(app: App) -> None:
    app.project()
    (app.part / "node_modules").touch()
    old = time.time() - 500
    os.utime(app.part / "node_modules", (old, old))
    os.utime(app.part / "package-lock.json", None)
    assert app.run("preflight").code == 0
    assert [c for c in app.calls("npm") if c.argv[:1] == ["ci"]]


def test_preflight_skips_npm_ci_when_node_modules_is_newer_than_the_lock(
    app: App,
) -> None:
    app.project()
    os.utime(app.part / "node_modules", None)
    assert app.run("preflight").code == 0
    assert not [c for c in app.calls("npm") if c.argv[:1] == ["ci"]]


def test_preflight_skips_npm_ci_when_the_hidden_lock_is_newer_than_the_lock(
    app: App,
) -> None:
    app.project()
    old = time.time() - 2000
    os.utime(app.part / "node_modules", (old, old))
    hidden = app.part / "node_modules" / ".package-lock.json"
    hidden.write_text("{}")
    os.utime(app.part / "node_modules", (old, old))
    os.utime(hidden, None)
    assert app.run("preflight").code == 0
    assert not [c for c in app.calls("npm") if c.argv[:1] == ["ci"]]


def test_preflight_runs_npm_ci_when_the_hidden_lock_is_older_than_the_lock(
    app: App,
) -> None:
    app.project()
    hidden = app.part / "node_modules" / ".package-lock.json"
    hidden.write_text("{}")
    older = time.time() - 2000
    os.utime(hidden, (older, older))
    os.utime(app.part / "node_modules", None)
    assert app.run("preflight").code == 0
    assert [c for c in app.calls("npm") if c.argv[:1] == ["ci"]]


def test_preflight_exits_2_with_the_fix_when_npm_ci_fails(app: App) -> None:
    app.project()
    (app.part / "node_modules").rmdir()
    app.canned("ci", "npm ERR! lock file out of sync\n", rc=1)
    app.canned("npm", "npm ERR! lock file out of sync\n", rc=1)
    result = app.run("preflight")
    assert result.code == 2
    assert "npm" in result.text


# --- setup ---------------------------------------------------------------------------------


def test_setup_passes_for_a_complete_project(app: App) -> None:
    app.project()
    assert app.run("setup").code == 0


def test_setup_fails_without_package_json(app: App) -> None:
    app.project()
    (app.part / "package.json").unlink()
    result = app.run("setup")
    assert result.code != 0
    assert "package.json" in result.text


def test_setup_fails_without_vite_config(app: App) -> None:
    app.project()
    (app.part / "vite.config.ts").unlink()
    result = app.run("setup")
    assert result.code != 0
    assert "vite.config.ts" in result.text


def test_setup_fails_without_tsconfig(app: App) -> None:
    app.project()
    (app.part / "tsconfig.json").unlink()
    result = app.run("setup")
    assert result.code != 0
    assert "tsconfig.json" in result.text


@pytest.mark.parametrize("compiler_options", [{"strict": False}, {}])
def test_setup_fails_when_tsconfig_is_not_strict(
    app: App, compiler_options: dict[str, bool]
) -> None:
    app.project()
    app.write("tsconfig.json", json.dumps({"compilerOptions": compiler_options}))
    result = app.run("setup")
    assert result.code != 0
    assert "strict" in result.text


@pytest.mark.parametrize(
    "missing", ["vitest", "typescript", "@vitest/coverage-v8", "@playwright/test"]
)
def test_setup_names_a_missing_dev_dependency(app: App, missing: str) -> None:
    app.project()
    deps = {d: "^1.0.0" for d in _DEV_DEPS if d != missing}
    app.write("package.json", json.dumps({"name": "demo", "devDependencies": deps}))
    result = app.run("setup")
    assert result.code != 0
    assert missing in result.text


# --- build-test ----------------------------------------------------------------------------


def test_build_test_runs_tsc_noemit_then_vitest_with_coverage(app: App) -> None:
    app.project()
    result = app.run("build-test")
    assert result.code == 0
    tsc = app.calls("tsc")
    vitest = app.calls("vitest")
    assert len(tsc) == 1 and len(vitest) == 1
    assert tsc[0].tool == "npx" and "--no-install" in tsc[0].argv
    assert "--noEmit" in tsc[0].tool_args
    assert _has_flag(tsc[0], "-p", ".") or _has_flag(tsc[0], "--project", ".")
    assert Path(tsc[0].cwd).resolve() == app.part
    names = [c.name for c in app.calls()]
    assert names.index("tsc") < names.index("vitest")


def test_build_test_vitest_run_writes_junit_and_json_coverage_into_results(
    app: App,
) -> None:
    app.project()
    app.run("build-test")
    call = app.calls("vitest")[0]
    assert call.tool_args[0] == "run"
    assert Path(call.cwd).resolve() == app.part
    assert any(a.startswith("--coverage") for a in call.argv)
    assert "junit" in call.joined
    assert f"{app.results}/junit.xml" in call.joined
    assert f"{app.results}/coverage" in call.joined
    assert "json" in call.joined


def test_build_test_leaves_journeys_out_of_vitest(app: App) -> None:
    app.project()
    app.run("build-test")
    call = app.calls("vitest")[0]
    excludes = [
        a
        for i, a in enumerate(call.argv)
        if a.startswith("--exclude") or (i and call.argv[i - 1] == "--exclude")
    ]
    assert any("journey" in a for a in excludes)


def test_build_test_scope_limits_vitest_to_that_modules_tests(app: App) -> None:
    app.project()
    app.scope = "counter"
    app.run("build-test")
    call = app.calls("vitest")[0]
    assert "tests/counter" in call.joined


def test_build_test_without_scope_names_no_module_folder(app: App) -> None:
    app.project()
    app.run("build-test")
    assert "tests/counter" not in app.calls("vitest")[0].joined


def test_build_test_turns_each_tsc_error_into_a_bull_fail_line(app: App) -> None:
    app.project()
    app.canned(
        "tsc",
        "src/Modules/counter/a.ts(3,5): error TS2322: Type 'string' is not assignable to type 'number'.\n"
        "src/wiring.ts(10,1): error TS2304: Cannot find name 'x'.\n",
        rc=2,
    )
    result = app.run("build-test")
    assert result.code != 0
    assert result.fails == ["tsc src/Modules/counter/a.ts:3", "tsc src/wiring.ts:10"]


def test_build_test_fails_when_vitest_fails(app: App) -> None:
    app.project()
    app.canned("vitest", "1 failed\n", rc=1)
    assert app.run("build-test").code != 0


def test_build_test_with_a_nonzero_tsc_and_no_parsable_error_still_fails(
    app: App,
) -> None:
    app.project()
    app.canned("tsc", "error TS5058: The specified path does not exist.\n", rc=1)
    assert app.run("build-test").code != 0


# --- build-test-fast -----------------------------------------------------------------------


def test_fast_runs_tsc_then_vitest_on_the_modules_tests_without_coverage(
    app: App,
) -> None:
    app.project()
    result = app.run("build-test-fast", "counter")
    assert result.code == 0
    names = [c.name for c in app.calls()]
    assert names.index("tsc") < names.index("vitest")
    call = app.calls("vitest")[0]
    assert call.tool_args[0] == "run"
    assert "tests/counter" in call.joined
    assert not any(a.startswith("--coverage") for a in call.argv)
    assert f"{app.results}/junit.xml" in call.joined


def test_fast_reports_tsc_errors_as_bull_fail_lines(app: App) -> None:
    app.project()
    app.canned("tsc", "src/Modules/counter/b.tsx(7,2): error TS2551: nope\n", rc=2)
    result = app.run("build-test-fast", "counter")
    assert result.code != 0
    assert result.fails == ["tsc src/Modules/counter/b.tsx:7"]


def test_fast_fails_when_vitest_fails(app: App) -> None:
    app.project()
    app.canned("vitest", rc=1)
    assert app.run("build-test-fast", "counter").code != 0


# --- lint ----------------------------------------------------------------------------------


def _eslint_json(app: App, *findings: tuple[str, list[int]]) -> str:
    return json.dumps(
        [
            {
                "filePath": str(app.part / rel),
                "messages": [{"line": n, "ruleId": "x", "severity": 2} for n in lines],
            }
            for rel, lines in findings
        ]
    )


def test_lint_runs_eslint_with_no_warnings_on_the_modules_source_and_tests(
    app: App,
) -> None:
    app.project()
    app.canned("eslint", "[]")
    result = app.run("lint", "counter")
    assert result.code == 0
    call = app.calls("eslint")[0]
    assert call.tool == "npx" and "--no-install" in call.argv
    assert Path(call.cwd).resolve() == app.part
    assert _has_flag(call, "--max-warnings", "0")
    assert "src/Modules/counter" in call.joined
    assert "tests/counter" in call.joined


def test_lint_uses_the_apps_eslint_config_when_present(app: App) -> None:
    app.project()
    app.write("eslint.config.js", "export default [];\n")
    app.canned("eslint", "[]")
    app.run("lint", "counter")
    joined = app.calls("eslint")[0].joined
    assert str(app.part / "eslint.config.js") in joined or "eslint.config.js" in joined
    assert "lint/eslint.config.js" not in joined


def test_lint_falls_back_to_the_stacks_eslint_config(app: App) -> None:
    app.project()
    app.canned("eslint", "[]")
    app.run("lint", "counter")
    joined = app.calls("eslint")[0].joined
    assert str(_STACK_DIR / "lint" / "eslint.config.js") in joined


def test_lint_turns_each_finding_into_a_bull_fail_line_with_a_relative_path(
    app: App,
) -> None:
    app.project()
    app.canned(
        "eslint",
        _eslint_json(
            app,
            ("src/Modules/counter/a.ts", [4, 9]),
            ("tests/counter/a.test.ts", [2]),
        ),
        rc=1,
    )
    result = app.run("lint", "counter")
    assert result.code != 0
    assert result.fails == [
        "lint src/Modules/counter/a.ts:4",
        "lint src/Modules/counter/a.ts:9",
        "lint tests/counter/a.test.ts:2",
    ]


def test_lint_skips_files_without_findings(app: App) -> None:
    app.project()
    app.canned(
        "eslint",
        json.dumps(
            [{"filePath": str(app.part / "src/Modules/counter/ok.ts"), "messages": []}]
        ),
    )
    result = app.run("lint", "counter")
    assert result.code == 0
    assert result.fails == []


def test_lint_fails_when_eslint_crashes_without_findings(app: App) -> None:
    app.project()
    app.canned("eslint", "Oops! Something went wrong\n", rc=2)
    assert app.run("lint", "counter").code != 0


# --- rerun ---------------------------------------------------------------------------------


def test_rerun_runs_vitest_on_the_failed_files_with_their_names(app: App) -> None:
    app.project()
    ids = [
        "tests/counter/a.test.ts::adds one",
        "tests/counter/b.test.tsx::shows zero",
    ]
    result = app.run("rerun", *ids)
    assert result.code == 0
    call = app.calls("vitest")[0]
    assert call.tool_args[0] == "run"
    assert "tests/counter/a.test.ts" in call.argv
    assert "tests/counter/b.test.tsx" in call.argv
    assert "-t" in call.argv
    patterns = [call.argv[i + 1] for i, a in enumerate(call.argv[:-1]) if a == "-t"]
    assert any("adds one" in p for p in patterns)
    assert any("shows zero" in p for p in patterns)
    assert f"{app.results}/junit.xml" in call.joined


def test_rerun_keeps_the_describe_separator_in_the_name_pattern(app: App) -> None:
    app.project()
    result = app.run("rerun", "tests/counter/a.test.ts::Counter > adds one")
    assert result.code == 0
    call = app.calls("vitest")[0]
    patterns = [call.argv[i + 1] for i, a in enumerate(call.argv[:-1]) if a == "-t"]
    assert any("Counter > adds one" in p for p in patterns)


def test_rerun_fails_when_vitest_still_fails(app: App) -> None:
    app.project()
    app.canned("vitest", rc=1)
    assert app.run("rerun", "tests/counter/a.test.ts::adds one").code != 0


# --- journeys ------------------------------------------------------------------------------


def test_journeys_build_with_vite_then_run_playwright_on_chromium(app: App) -> None:
    app.project()
    result = app.run("journeys")
    assert result.code == 0
    builds = [c for c in app.calls("vite") if c.tool_args[:1] == ["build"]]
    assert len(builds) == 1
    names = [c.name for c in app.calls()]
    assert names.index("vite") < names.index("playwright")
    pw = app.calls("playwright")[0]
    assert pw.tool_args[0] == "test"
    assert Path(pw.cwd).resolve() == app.part
    assert "tests/journey" in pw.joined
    assert "chromium" in pw.joined


def _ci_calls(app: App) -> list[Call]:
    return [c for c in app.calls("npm") if c.argv[:1] == ["ci"]]


def test_journeys_run_npm_ci_before_the_build_when_node_modules_is_missing(
    app: App,
) -> None:
    app.project()
    (app.part / "node_modules").rmdir()
    result = app.run("journeys")
    assert result.code == 0
    ci = _ci_calls(app)
    assert len(ci) == 1
    assert Path(ci[0].cwd).resolve() == app.part
    names = [c.name for c in app.calls()]
    npm_at = max(i for i, n in enumerate(names) if n in ("ci", "npm"))
    assert npm_at < names.index("vite") < names.index("playwright")


def test_journeys_run_npm_ci_when_the_lock_file_is_newer(app: App) -> None:
    app.project()
    old = time.time() - 500
    os.utime(app.part / "node_modules", (old, old))
    os.utime(app.part / "package-lock.json", None)
    assert app.run("journeys").code == 0
    assert len(_ci_calls(app)) == 1


def test_journeys_run_npm_ci_when_the_hidden_lock_is_older_than_the_lock(
    app: App,
) -> None:
    app.project()
    hidden = app.part / "node_modules" / ".package-lock.json"
    hidden.write_text("{}")
    older = time.time() - 2000
    os.utime(hidden, (older, older))
    os.utime(app.part / "node_modules", None)
    assert app.run("journeys").code == 0
    assert len(_ci_calls(app)) == 1


def test_journeys_skip_npm_ci_when_node_modules_is_fresh(app: App) -> None:
    app.project()
    os.utime(app.part / "node_modules", None)
    assert app.run("journeys").code == 0
    assert _ci_calls(app) == []
    assert app.calls("playwright")


def test_journeys_exit_2_with_the_fix_and_run_nothing_when_npm_ci_fails(
    app: App,
) -> None:
    app.project()
    (app.part / "node_modules").rmdir()
    app.canned("ci", "npm ERR! lock file out of sync\n", rc=1)
    app.canned("npm", "npm ERR! lock file out of sync\n", rc=1)
    result = app.run("journeys")
    assert result.code == 2
    assert "npm" in result.text
    assert app.calls("vite") == []
    assert app.calls("playwright") == []


def test_journeys_keep_traces_only_for_failures_in_results(app: App) -> None:
    app.project()
    app.run("journeys")
    pw = app.calls("playwright")[0]
    assert "retain-on-failure" in pw.joined
    assert f"{app.results}/playwright" in pw.joined


def test_journeys_pass_the_consumed_services_url_to_vite_and_playwright(
    app: App,
) -> None:
    app.project()
    app.extra_env["BULL_URL_API"] = "http://127.0.0.1:8123"
    app.run("journeys")
    assert app.calls("vite")[0].env.get("BULL_API_URL") == "http://127.0.0.1:8123"
    assert app.calls("playwright")[0].env.get("BULL_API_URL") == "http://127.0.0.1:8123"


def test_journeys_fail_when_playwright_fails(app: App) -> None:
    app.project()
    app.canned("playwright", "1 failed\n", rc=1)
    assert app.run("journeys").code != 0


def test_journeys_stop_when_the_vite_build_fails(app: App) -> None:
    app.project()
    app.canned("vite", "build failed\n", rc=1)
    result = app.run("journeys")
    assert result.code != 0
    assert app.calls("playwright") == []


# --- dev -----------------------------------------------------------------------------------


def test_dev_runs_vite_with_mocks_switched_on(app: App) -> None:
    app.project()
    result = app.run("dev")
    assert result.code == 0
    call = app.calls("vite")[0]
    assert call.tool == "npx" and "--no-install" in call.argv
    assert call.tool_args[:1] != ["build"]
    assert call.env.get("VITE_BULL_MOCKS") == "1"
    assert Path(call.cwd).resolve() == app.part


def test_dev_passes_on_vites_exit_code(app: App) -> None:
    app.project()
    app.canned("vite", rc=3)
    assert app.run("dev").code != 0


# --- in-process: `gates.main(argv)` with the same fakes ---------------------------------------
#
# The same fake `node`/`npm`/`npx` on PATH, but `gates.main` runs inside this process: the
# `BULL_*` environment and cwd are monkeypatched, and the output comes from `capsys`.


class InProc:
    def __init__(self, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
        self.app = app
        self.mp = monkeypatch

    def main(self, *args: str) -> int:
        from bull.Modules.stack_react_web.react_web import gates

        a = self.app
        self.mp.setenv("PATH", str(a.bin))
        self.mp.setenv("FAKE_DIR", str(a.fake))
        self.mp.setenv("BULL_PART", "web")
        self.mp.setenv("BULL_PART_ROOT", str(a.part))
        self.mp.setenv("BULL_APP_ROOT", str(a.part))
        self.mp.setenv("BULL_RESULTS", str(a.results))
        self.mp.setenv("BULL_STACK_DIR", str(_STACK_DIR))
        self.mp.setenv("BULL_ADOPT_MODE", "0")
        self.mp.setenv("BULL_SCOPE_MODULE", a.scope)
        self.mp.setenv(
            "BULL_SETTINGS", json.dumps({"source_dir": "src", "test_dir": "tests"})
        )
        self.mp.setenv("HOME", str(a.root))
        for key, value in a.extra_env.items():
            self.mp.setenv(key, value)
        self.mp.chdir(a.part)
        return gates.main(list(args))


@pytest.fixture
def inproc(app: App, monkeypatch: pytest.MonkeyPatch) -> InProc:
    return InProc(app, monkeypatch)


def _fails(capsys: pytest.CaptureFixture[str]) -> tuple[list[str], str]:
    captured = capsys.readouterr()
    fails = [
        line[len("bull-fail:") :].strip()
        for line in captured.out.splitlines()
        if line.startswith("bull-fail:")
    ]
    return fails, captured.out + captured.err


@pytest.mark.parametrize("argv", [(), ("bogus",)])
def test_main_prints_usage_and_returns_2_for_no_or_unknown_step(
    inproc: InProc, capsys: pytest.CaptureFixture[str], argv: tuple[str, ...]
) -> None:
    assert inproc.main(*argv) == 2
    assert "usage" in _fails(capsys)[1].lower()


def test_main_preflight_passes_with_a_current_node_and_installed_modules(
    app: App, inproc: InProc
) -> None:
    app.project()
    assert inproc.main("preflight") == 0
    assert app.calls("npm") == []


def test_main_preflight_runs_npm_ci_when_node_modules_is_missing(
    app: App, inproc: InProc
) -> None:
    app.project()
    (app.part / "node_modules").rmdir()
    assert inproc.main("preflight") == 0
    assert any(c.tool == "npm" and "ci" in c.argv for c in app.calls())


def test_main_preflight_without_node_returns_2_with_the_fix(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    app.uninstall("node")
    assert inproc.main("preflight") == 2
    assert "nodejs.org" in _fails(capsys)[1]


def test_main_preflight_rejects_node_older_than_20(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    (app.fake / "node.version").write_text("v18.19.0\n")
    assert inproc.main("preflight") == 2
    assert "20" in _fails(capsys)[1]


def test_main_setup_passes_for_a_complete_project(app: App, inproc: InProc) -> None:
    app.project()
    assert inproc.main("setup") == 0


def test_main_setup_fails_when_tsconfig_is_not_strict(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    app.write("tsconfig.json", json.dumps({"compilerOptions": {"strict": False}}))
    assert inproc.main("setup") != 0
    assert "strict" in _fails(capsys)[1]


def test_main_setup_names_a_missing_dev_dependency(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    deps = dict.fromkeys(_DEV_DEPS, "^1.0.0")
    del deps["openapi-fetch"]
    app.write("package.json", json.dumps({"name": "d", "devDependencies": deps}))
    assert inproc.main("setup") != 0
    assert "openapi-fetch" in _fails(capsys)[1]


def test_main_build_test_runs_tsc_then_vitest_with_coverage(
    app: App, inproc: InProc
) -> None:
    app.project()
    assert inproc.main("build-test") == 0
    names = [c.name for c in app.calls()]
    assert names.index("tsc") < names.index("vitest")
    assert any("--coverage" in a for a in app.calls("vitest")[0].argv)


def test_main_build_test_reports_tsc_errors_as_bull_fail_lines(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    app.canned("tsc", "src/wiring.ts(10,1): error TS2304: Cannot find name 'x'.\n", 2)
    assert inproc.main("build-test") != 0
    assert _fails(capsys)[0] == ["tsc src/wiring.ts:10"]


def test_main_build_test_scope_limits_vitest_to_the_module(
    app: App, inproc: InProc
) -> None:
    app.project()
    app.scope = "counter"
    assert inproc.main("build-test") == 0
    assert "tests/counter" in app.calls("vitest")[0].joined


def test_main_build_test_fails_when_vitest_fails(app: App, inproc: InProc) -> None:
    app.project()
    app.canned("vitest", "1 failed\n", rc=1)
    assert inproc.main("build-test") != 0


def test_main_build_test_fast_runs_the_modules_tests_without_coverage(
    app: App, inproc: InProc
) -> None:
    app.project()
    assert inproc.main("build-test-fast", "counter") == 0
    call = app.calls("vitest")[0]
    assert "tests/counter" in call.joined
    assert not any("--coverage" in a for a in call.argv)


def test_main_build_test_fast_without_a_module_returns_2(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    assert inproc.main("build-test-fast") == 2
    assert "usage" in _fails(capsys)[1].lower()


def test_main_lint_turns_findings_into_bull_fail_lines(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    app.canned("eslint", _eslint_json(app, ("src/Modules/counter/a.ts", [4, 9])), rc=1)
    assert inproc.main("lint", "counter") != 0
    assert _fails(capsys)[0] == [
        "lint src/Modules/counter/a.ts:4",
        "lint src/Modules/counter/a.ts:9",
    ]


def test_main_lint_passes_on_a_clean_module_with_no_warnings_allowed(
    app: App, inproc: InProc
) -> None:
    app.project()
    app.canned("eslint", "[]")
    assert inproc.main("lint", "counter") == 0
    assert _has_flag(app.calls("eslint")[0], "--max-warnings", "0")


def test_main_lint_prefers_the_apps_eslint_config(app: App, inproc: InProc) -> None:
    app.project()
    app.write("eslint.config.js", "export default [];\n")
    app.canned("eslint", "[]")
    assert inproc.main("lint", "counter") == 0
    assert "eslint.config.js" in app.calls("eslint")[0].joined


def test_main_rerun_runs_vitest_on_the_failed_files_and_names(
    app: App, inproc: InProc
) -> None:
    app.project()
    assert inproc.main("rerun", "tests/counter/a.test.ts::suite > adds one") == 0
    call = app.calls("vitest")[0]
    assert "tests/counter/a.test.ts" in call.argv
    assert "suite > adds one" in call.joined


def test_main_rerun_fails_when_vitest_still_fails(app: App, inproc: InProc) -> None:
    app.project()
    app.canned("vitest", "1 failed\n", rc=1)
    assert inproc.main("rerun", "tests/counter/a.test.ts::adds one") != 0


def test_main_journeys_build_then_run_playwright_with_the_service_url(
    app: App, inproc: InProc
) -> None:
    app.project()
    app.extra_env["BULL_URL_API"] = "http://127.0.0.1:8123"
    assert inproc.main("journeys") == 0
    names = [c.name for c in app.calls()]
    assert names.index("vite") < names.index("playwright")
    assert app.calls("playwright")[0].env.get("BULL_API_URL") == "http://127.0.0.1:8123"


def test_main_journeys_run_npm_ci_when_node_modules_is_missing(
    app: App, inproc: InProc
) -> None:
    app.project()
    (app.part / "node_modules").rmdir()
    assert inproc.main("journeys") == 0
    calls = app.calls()
    ci = [i for i, c in enumerate(calls) if c.tool == "npm" and "ci" in c.argv]
    vite = [i for i, c in enumerate(calls) if c.name == "vite"]
    assert ci and vite and ci[0] < vite[0]


def test_main_journeys_return_2_with_the_fix_when_npm_ci_fails(
    app: App, inproc: InProc
) -> None:
    app.project()
    (app.part / "node_modules").rmdir()
    app.canned("npm", "boom\n", rc=1)
    assert inproc.main("journeys") == 2
    assert app.calls("vite") == []


def test_main_journeys_fail_when_playwright_fails(app: App, inproc: InProc) -> None:
    app.project()
    app.canned("playwright", "1 failed\n", rc=1)
    assert inproc.main("journeys") != 0


def test_main_journeys_stop_when_the_vite_build_fails(app: App, inproc: InProc) -> None:
    app.project()
    app.canned("vite", "build failed\n", rc=1)
    assert inproc.main("journeys") != 0
    assert app.calls("playwright") == []


def test_main_dev_runs_vite_with_mocks_on(app: App, inproc: InProc) -> None:
    app.project()
    assert inproc.main("dev") == 0
    assert app.calls("vite")[0].env.get("VITE_BULL_MOCKS") == "1"


def test_main_dev_passes_on_vites_exit_code(app: App, inproc: InProc) -> None:
    app.project()
    app.canned("vite", rc=3)
    assert inproc.main("dev") != 0


def test_main_returns_2_when_the_tools_cannot_be_started(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    (app.bin / "npx").write_text("not a runnable file")
    (app.bin / "npx").chmod(0o755)
    assert inproc.main("build-test") == 2
    assert "npx" in _fails(capsys)[1]


# --- in-process: result files, project checks and defensive cases ------------------------------

_JUNIT_TWO_BAD = """<?xml version="1.0"?>
<testsuites><testsuite name="a">
<testcase classname="tests/counter/a.test.ts" name="suite &gt; passes"/>
<testcase classname="tests/counter/a.test.ts" name="suite &gt; fails"><failure message="x"/></testcase>
<testcase classname="tests/counter/b.test.ts" name="throws"><error message="boom"/></testcase>
</testsuite></testsuites>
"""


def _vitest_writes(
    monkeypatch: pytest.MonkeyPatch, content: str, *, unreadable: bool = False
) -> None:
    """Make the (fake) vitest write `content` as its JUnit file, as the real one would."""
    from bull.Modules.stack_react_web.react_web import gates

    real = gates._npx

    def wrapped(env: Any, tool: str, args: Any, *rest: Any, **kw: Any) -> Any:
        if tool == "vitest":
            env.junit.parent.mkdir(parents=True, exist_ok=True)
            env.junit.write_text(content)
            if unreadable:
                env.junit.chmod(0)
        return real(env, tool, args, *rest, **kw)

    monkeypatch.setattr(gates, "_npx", wrapped)


_BAD_IDS = [
    "test tests/counter/a.test.ts::suite > fails",
    "test tests/counter/b.test.ts::throws",
]


def test_main_build_test_names_each_failed_and_errored_test(
    app: App,
    inproc: InProc,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app.project()
    app.canned("vitest", "", rc=1)
    _vitest_writes(monkeypatch, _JUNIT_TWO_BAD)
    assert inproc.main("build-test") != 0
    assert _fails(capsys)[0] == _BAD_IDS


def test_main_build_test_fast_names_each_failed_and_errored_test(
    app: App,
    inproc: InProc,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app.project()
    app.canned("vitest", "", rc=1)
    _vitest_writes(monkeypatch, _JUNIT_TWO_BAD)
    assert inproc.main("build-test-fast", "counter") != 0
    assert _fails(capsys)[0] == _BAD_IDS


def test_main_rerun_names_each_failed_and_errored_test(
    app: App,
    inproc: InProc,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app.project()
    app.canned("vitest", "", rc=1)
    _vitest_writes(monkeypatch, _JUNIT_TWO_BAD)
    assert inproc.main("rerun", "tests/counter/a.test.ts::suite > fails") != 0
    assert _fails(capsys)[0] == _BAD_IDS


@pytest.mark.parametrize("content", ["<testsuites><oops", ""])
def test_main_build_test_gives_no_test_labels_for_a_malformed_junit_file(
    app: App,
    inproc: InProc,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    content: str,
) -> None:
    app.project()
    app.canned("vitest", "", rc=1)
    _vitest_writes(monkeypatch, content)
    assert inproc.main("build-test") == 1
    assert _fails(capsys)[0] == []


def test_main_build_test_gives_no_test_labels_for_an_unreadable_junit_file(
    app: App,
    inproc: InProc,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app.project()
    app.canned("vitest", "", rc=1)
    _vitest_writes(monkeypatch, _JUNIT_TWO_BAD, unreadable=True)
    try:
        assert inproc.main("build-test") == 1
    finally:
        (app.results / "junit.xml").chmod(0o644)
    assert _fails(capsys)[0] == []


def test_main_build_test_gives_no_test_labels_when_vitest_wrote_no_junit(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    app.canned("vitest", "", rc=1)
    assert inproc.main("build-test") == 1
    assert _fails(capsys)[0] == []


def test_main_build_test_clears_stale_junit_and_coverage_before_running(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    (app.results / "junit.xml").write_text(_JUNIT_TWO_BAD)
    (app.results / "coverage").mkdir()
    (app.results / "coverage" / "coverage-final.json").write_text("{}")
    app.canned("vitest", "", rc=1)
    assert inproc.main("build-test") == 1
    assert not (app.results / "junit.xml").exists()
    assert not (app.results / "coverage").exists()
    assert _fails(capsys)[0] == []


@pytest.mark.parametrize(
    "args", [("build-test-fast", "counter"), ("rerun", "tests/counter/a.test.ts::x")]
)
def test_main_fast_and_rerun_clear_a_stale_junit_file(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str], args: tuple[str, ...]
) -> None:
    app.project()
    (app.results / "junit.xml").write_text(_JUNIT_TWO_BAD)
    app.canned("vitest", "", rc=1)
    assert inproc.main(*args) == 1
    assert not (app.results / "junit.xml").exists()
    assert _fails(capsys)[0] == []


# --- setup ---------------------------------------------------------------------------------


def test_main_setup_reads_tsconfig_with_comments_and_trailing_commas(
    app: App, inproc: InProc
) -> None:
    app.project()
    app.write(
        "tsconfig.json",
        """{
  // the compiler options
  "compilerOptions": {
    /* strict mode */
    "strict": true,
    "paths": { "@/*": ["http://not-a-comment/*"] },
  },
}
""",
    )
    assert inproc.main("setup") == 0


def test_main_setup_does_not_count_a_commented_out_strict(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    app.write(
        "tsconfig.json",
        '{\n  "compilerOptions": {\n    // "strict": true,\n    "target": "es2022",\n  }\n}\n',
    )
    assert inproc.main("setup") == 1
    fails, text = _fails(capsys)
    assert fails == ["tsconfig.json not strict"]
    assert "strict" in text


def test_main_setup_without_package_json_reports_the_missing_file_and_its_fix(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    (app.part / "package.json").unlink()
    assert inproc.main("setup") == 1
    fails, text = _fails(capsys)
    assert fails == ["package.json missing"]
    assert "npm create vite" in text


def test_main_setup_without_vite_config_reports_it(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    (app.part / "vite.config.ts").unlink()
    assert inproc.main("setup") == 1
    fails, text = _fails(capsys)
    assert fails == ["vite.config.ts missing"]
    assert "vite.config.ts" in text


def test_main_setup_without_tsconfig_reports_it_with_the_fix(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    (app.part / "tsconfig.json").unlink()
    assert inproc.main("setup") == 1
    fails, text = _fails(capsys)
    assert fails == ["tsconfig.json missing"]
    assert '"strict": true' in text


def test_main_setup_reports_an_unparseable_package_json(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    app.write("package.json", "{ not json")
    assert inproc.main("setup") == 1
    assert _fails(capsys)[0] == ["package.json unreadable"]


def test_main_setup_reports_a_package_json_that_is_not_text(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    (app.part / "package.json").write_bytes(b"\xff\xfe\x00{")
    assert inproc.main("setup") == 1
    assert _fails(capsys)[0] == ["package.json unreadable"]


def test_main_setup_reports_an_unparseable_tsconfig(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    app.write("tsconfig.json", "{ nope")
    assert inproc.main("setup") == 1
    fails, text = _fails(capsys)
    assert fails == ["tsconfig.json unreadable"]
    assert "strict" in text


# --- preflight and journeys: npm and node_modules ------------------------------------------


def test_main_preflight_without_npm_returns_2_with_the_fix(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    app.uninstall("npm")
    assert inproc.main("preflight") == 2
    text = _fails(capsys)[1]
    assert "npm" in text
    assert "nodejs.org" in text


def test_main_preflight_skips_npm_ci_when_there_is_no_lock_file(
    app: App, inproc: InProc
) -> None:
    app.project()
    (app.part / "package-lock.json").unlink()
    assert inproc.main("preflight") == 0
    assert app.calls("npm") == []


def test_main_preflight_skips_npm_ci_without_package_json(
    app: App, inproc: InProc
) -> None:
    app.project()
    (app.part / "package.json").unlink()
    (app.part / "node_modules").rmdir()
    assert inproc.main("preflight") == 0
    assert app.calls("npm") == []


def test_main_journeys_skip_npm_ci_without_package_json(
    app: App, inproc: InProc
) -> None:
    app.project()
    (app.part / "package.json").unlink()
    (app.part / "node_modules").rmdir()
    assert inproc.main("journeys") == 0
    assert app.calls("npm") == []
    assert app.calls("vite")


# --- dev -----------------------------------------------------------------------------------


def test_main_dev_stopped_with_ctrl_c_exits_130_without_a_traceback(
    app: App,
    inproc: InProc,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from bull.Modules.stack_react_web.react_web import gates

    app.project()

    def interrupted(*_a: Any, **_k: Any) -> Any:
        raise KeyboardInterrupt

    monkeypatch.setattr(gates.subprocess, "run", interrupted)
    assert inproc.main("dev") == 130
    assert "Traceback" not in _fails(capsys)[1]


def test_main_dev_returns_2_with_the_node_fix_when_npx_cannot_be_started(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    (app.bin / "npx").write_text("not a runnable file")
    (app.bin / "npx").chmod(0o755)
    assert inproc.main("dev") == 2
    text = _fails(capsys)[1]
    assert "npx" in text
    assert "nodejs.org" in text


# --- bad arguments and bad settings --------------------------------------------------------


@pytest.mark.parametrize(
    "args",
    [
        ("preflight", "x"),
        ("setup", "x"),
        ("build-test", "x"),
        ("journeys", "x"),
        ("dev", "x"),
    ],
)
def test_main_a_step_that_takes_no_arguments_rejects_some_with_a_usage_error(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str], args: tuple[str, ...]
) -> None:
    app.project()
    assert inproc.main(*args) == 2
    text = _fails(capsys)[1]
    assert "takes no arguments" in text
    assert "usage" in text.lower()


def test_main_rerun_without_test_ids_is_a_usage_error(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    assert inproc.main("rerun") == 2
    assert "usage" in _fails(capsys)[1].lower()
    assert app.calls("vitest") == []


def test_main_settings_that_are_not_json_are_a_usage_error(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    app.extra_env["BULL_SETTINGS"] = "not json"
    assert inproc.main("build-test") == 2
    text = _fails(capsys)[1]
    assert "BULL_SETTINGS" in text
    assert "usage" in text.lower()
    assert app.calls() == []


def test_main_settings_that_are_not_an_object_fall_back_to_the_defaults(
    app: App, inproc: InProc
) -> None:
    app.project()
    app.extra_env["BULL_SETTINGS"] = "[1, 2]"
    assert inproc.main("build-test-fast", "counter") == 0
    assert "tests/counter" in app.calls("vitest")[0].joined


# --- lint output ---------------------------------------------------------------------------


def test_main_lint_echoes_output_that_is_not_eslint_json_and_fails_on_a_bad_exit(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    app.canned("eslint", "Oops: config is broken\n", rc=2)
    assert inproc.main("lint", "counter") == 1
    fails, text = _fails(capsys)
    assert "Oops: config is broken" in text
    assert fails == ["lint"]


@pytest.mark.parametrize("output", ["Oops: not json\n", "{}", '"text"'])
def test_main_lint_passes_when_the_output_is_not_a_findings_list_and_eslint_exits_0(
    app: App, inproc: InProc, output: str
) -> None:
    app.project()
    app.canned("eslint", output, rc=0)
    assert inproc.main("lint", "counter") == 0


def test_main_lint_skips_malformed_results_and_messages_and_reads_a_non_int_line_as_0(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    path = str(app.part / "src" / "Modules" / "counter" / "a.ts")
    payload = [
        "not a result",
        7,
        {"filePath": path, "messages": "not a list"},
        {
            "filePath": path,
            "messages": [
                "not a message",
                {"line": "3", "message": "bad line", "ruleId": "r1"},
                {"line": 5, "message": "good"},
            ],
        },
    ]
    app.canned("eslint", json.dumps(payload), rc=1)
    assert inproc.main("lint", "counter") == 1
    fails, text = _fails(capsys)
    assert fails == [
        "lint src/Modules/counter/a.ts:0",
        "lint src/Modules/counter/a.ts:5",
    ]
    assert "bad line (r1)" in text


def test_main_lint_shows_a_path_outside_the_part_root_in_full(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    outside = str(app.root / "elsewhere" / "other.ts")
    payload = [{"filePath": outside, "messages": [{"line": 2, "message": "m"}]}]
    app.canned("eslint", json.dumps(payload), rc=1)
    assert inproc.main("lint", "counter") == 1
    assert _fails(capsys)[0] == [f"lint {outside}:2"]


# --- prepare (feature night-run) -----------------------------------------------------------


def _npm_ci_calls(app: App) -> list[Call]:
    return [c for c in app.calls("npm") if c.argv[:1] == ["ci"]]


def test_prepare_runs_npm_ci_in_the_part_folder_and_exits_0(app: App) -> None:
    app.project()
    (app.part / "node_modules").rmdir()
    result = app.run("prepare")
    assert result.code == 0
    ci = _npm_ci_calls(app)
    assert len(ci) == 1
    assert Path(ci[0].cwd).resolve() == app.part


def test_prepare_runs_npm_ci_even_when_node_modules_is_newer_than_the_lock(
    app: App,
) -> None:
    app.project()
    os.utime(app.part / "node_modules", None)
    assert app.run("prepare").code == 0
    assert len(_npm_ci_calls(app)) == 1


def test_prepare_exits_1_with_the_fix_when_npm_ci_fails(app: App) -> None:
    app.project()
    app.canned("ci", "npm ERR! lock file out of sync\n", rc=1)
    app.canned("npm", "npm ERR! lock file out of sync\n", rc=1)
    result = app.run("prepare")
    assert result.code == 1
    assert "npm ci" in result.text
    assert "part" in result.text.lower() or str(app.part) in result.text


def test_prepare_rejects_arguments_with_a_usage_error(app: App) -> None:
    app.project()
    result = app.run("prepare", "extra")
    assert result.code == 2
    assert "usage" in result.text.lower()
    assert _npm_ci_calls(app) == []


def test_prepare_without_npm_exits_1_with_the_fix(app: App) -> None:
    app.project()
    app.uninstall("npm")
    result = app.run("prepare")
    assert result.code == 1
    assert "npm" in result.text.lower()


def test_main_prepare_runs_npm_ci_and_returns_0(app: App, inproc: InProc) -> None:
    app.project()
    assert inproc.main("prepare") == 0
    assert len(_npm_ci_calls(app)) == 1


def test_main_prepare_returns_1_when_npm_ci_fails(app: App, inproc: InProc) -> None:
    app.project()
    app.canned("npm", "npm ERR! boom\n", rc=1)
    assert inproc.main("prepare") == 1


def test_main_prepare_returns_1_naming_npm_when_npm_cannot_be_launched(
    app: App, inproc: InProc, capsys: pytest.CaptureFixture[str]
) -> None:
    app.project()
    app.uninstall("npm")
    assert inproc.main("prepare") == 1
    assert "npm" in _fails(capsys)[1].lower()
    assert _npm_ci_calls(app) == []
