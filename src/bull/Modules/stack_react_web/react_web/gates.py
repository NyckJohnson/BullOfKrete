"""react_web gate steps: `{python} {stack_dir}/gates.py <step> …`.

bull runs each step with its `BULL_*` environment (`BULL_PART_ROOT`, `BULL_RESULTS`,
`BULL_SCOPE_MODULE`, `BULL_SETTINGS`, and for journeys `BULL_URL_<PART>`). Every npm tool runs
as `npx --no-install <tool>` with the part root as its working folder (only `npm ci` is called
directly), so the app's own pinned versions are used and nothing is downloaded behind the
user's back. Paths handed to the tools are part-root-relative. Stdlib only: this file runs on
bull's interpreter.

Steps:
- `preflight`: `node` and `npm` on PATH, Node 20 or later (`node --version`); `npm ci` when
  `node_modules` is missing or older than `package-lock.json`. Any failure exits 2 with the fix
  (bull aborts the run).
- `prepare`: `npm ci` in the part folder, always (a fresh worktree has no `node_modules`, and
  one that looks current may still not match the lock file). A failure, including `npm` not
  being runnable, prints the fix and exits 1.
- `setup`: `package.json`, `tsconfig.json` with `compilerOptions.strict` true, `vite.config.ts`,
  and the dev dependencies the stack's rules name.
- `build-test`: `tsc --noEmit -p .` (each error → `bull-fail: tsc <file>:<line>`), then
  `vitest run` over the test folder minus `<test_dir>/journey` (or only `BULL_SCOPE_MODULE`'s
  tests) with v8 coverage (`json` reporter into `<results>/coverage/`) and JUnit into
  `<results>/junit.xml`. Vitest runs even after type errors: it doesn't type-check, so its
  results are still worth reporting.
- `build-test-fast <module>`: tsc as above, then Vitest on `<test_dir>/<module>/`, JUnit only.
- `lint <module>`: ESLint (`--format json --max-warnings 0`) on the module's source and tests,
  with the app's `eslint.config.*` when it has one, else `lint/eslint.config.js` beside this
  file; each finding → `bull-fail: lint <file>:<line>`.
- `rerun <ids…>`: Vitest on the failed ids' files (`<file>::<name>`) with `-t` matching their
  names, JUnit written.
- `journeys`: `npm ci` first when `node_modules` is missing or stale (bull runs no preflight
  before journeys; a failed install exits 2 with the fix), then `vite build`, then
  `playwright test <test_dir>/journey --project=chromium` with traces kept only for failures
  in `<results>/playwright/`. The consumed service part's URL
  (`BULL_URL_<PART>`) is handed to both as `BULL_API_URL`, which the app's `vite.config.ts`
  reads for its `/api` proxy.
- `dev`: `vite` with `VITE_BULL_MOCKS=1` (the composition root wires every module's mocks).

A failing test prints `bull-fail: test <file>::<name>`. A run with no tests does not fail a step
by itself (`--passWithNoTests`): bull reads the JUnit count and reports "no tests" itself. A tool
that can't be launched prints a message naming it and its fix and exits 2.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

_USAGE = (
    "usage: gates.py <step> [args]\n"
    "steps: preflight | prepare | setup | build-test | build-test-fast <module> | lint <module> | "
    "rerun <test ids…> | journeys | dev"
)
_NODE_HINT = "Install Node.js 20 or later from https://nodejs.org"
_MIN_NODE = 20
_JOURNEY = "journey"
_JUNIT = "junit.xml"
_COVERAGE_DIR = "coverage"
_PLAYWRIGHT_DIR = "playwright"
_ID_SEPARATOR = "::"
_URL_PREFIX = "BULL_URL_"
_API_URL = "BULL_API_URL"
_NODE_VERSION = re.compile(r"v?(\d+)\.")
_TSC_ERROR = re.compile(r"^(?P<file>[^\s(][^(]*)\((?P<line>\d+),\d+\): error TS\d+")
_APP_ESLINT_CONFIGS = (
    "eslint.config.js",
    "eslint.config.mjs",
    "eslint.config.cjs",
    "eslint.config.ts",
    "eslint.config.mts",
    "eslint.config.cts",
)
# JSON with comments and trailing commas (tsconfig files): strings are kept as they are.
_JSONC_NOISE = re.compile(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', re.DOTALL)
_TRAILING_COMMA = re.compile(r'("(?:\\.|[^"\\])*")|,(\s*[}\]])')
_JS_REGEX_SPECIAL = re.compile(r"[\\^$.*+?()[\]{}|/]")
_DEV_DEPENDENCIES = (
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
)
"""The dev dependencies `setup` requires in `package.json` (the ones setup.md installs)."""


class _UsageError(Exception):
    """A step was called with the wrong arguments or a bad environment."""


class _LaunchError(Exception):
    """A tool could not be started at all (missing, not executable): the run can't go on."""


@dataclass(frozen=True)
class _Env:
    """The parts of the step environment the steps use."""

    root: Path
    results: Path
    source_dir: str
    test_dir: str
    scope: str
    part: str

    @staticmethod
    def load() -> _Env:
        root = Path(os.environ.get("BULL_PART_ROOT") or Path.cwd())
        results = Path(os.environ.get("BULL_RESULTS") or root / "results")
        try:
            raw = json.loads(os.environ.get("BULL_SETTINGS") or "{}")
        except json.JSONDecodeError as exc:
            raise _UsageError(f"BULL_SETTINGS is not JSON: {exc}") from exc
        settings: dict[str, object] = raw if isinstance(raw, dict) else {}
        return _Env(
            root=root,
            results=results,
            source_dir=(_text(settings.get("source_dir")) or "src").rstrip("/"),
            test_dir=(_text(settings.get("test_dir")) or "tests").rstrip("/"),
            scope=os.environ.get("BULL_SCOPE_MODULE", ""),
            part=os.environ.get("BULL_PART", ""),
        )

    @property
    def junit(self) -> Path:
        return self.results / _JUNIT

    def module_tests(self, module: str) -> str:
        """The module's test folder with a trailing slash, so `counter` doesn't match `counter2`."""
        return f"{self.test_dir}/{module}/"


def _text(value: object) -> str:
    """`value` when it is a non-empty string, else ''."""
    return value if isinstance(value, str) else ""


# --- shared helpers ------------------------------------------------------------------------


def _executable(name: str) -> str:
    """The tool's path on PATH (finds `npx.cmd` on Windows), else its bare name."""
    return shutil.which(name) or name


def _run(
    env: _Env,
    argv: Sequence[str],
    extra_env: Mapping[str, str] | None = None,
    echo: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Run one tool in the part root, capturing (and by default echoing) its output.

    Raises `_LaunchError` when the tool can't be started (an `OSError` from the launch).
    """
    child_env = {**os.environ, **(extra_env or {})}
    try:
        done = subprocess.run(
            [_executable(argv[0]), *argv[1:]],
            cwd=env.root,
            env=child_env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise _LaunchError(
            f"could not run `{argv[0]}` ({exc.strerror or exc}): {_NODE_HINT}, then run "
            "`npm ci` in the part folder."
        ) from exc
    if echo:
        _echo(done.stdout)
    _echo(done.stderr)
    return done


def _echo(text: str) -> None:
    if text:
        print(text, end="" if text.endswith("\n") else "\n")


def _npx(
    env: _Env,
    tool: str,
    args: Sequence[str],
    extra_env: Mapping[str, str] | None = None,
    echo: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Run the app's own `tool` through `npx --no-install` (never downloads anything)."""
    return _run(env, ["npx", "--no-install", tool, *args], extra_env, echo)


def _fail(label: str) -> None:
    print(f"bull-fail: {label}")


def _clear(env: _Env, *names: str) -> None:
    """Remove earlier result files so a broken run can't be read as this one."""
    env.results.mkdir(parents=True, exist_ok=True)
    for name in names:
        path = env.results / name
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)


def _failed_tests(path: Path) -> list[str]:
    """Failed ids (`<file>::<name>`) from Vitest's JUnit file; empty when it can't be read."""
    if not path.is_file():
        return []
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError):
        return []
    return [
        f"{case.get('classname', '')}{_ID_SEPARATOR}{case.get('name', '')}"
        for case in root.iter("testcase")
        if case.find("failure") is not None or case.find("error") is not None
    ]


def _read_jsonc(path: Path) -> object:
    """Parse a JSON file that may hold comments and trailing commas.

    Raises `OSError`, `UnicodeDecodeError` or `ValueError` (a `json.JSONDecodeError`).
    """
    text = path.read_text(encoding="utf-8")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        cleaned = _JSONC_NOISE.sub(lambda m: m.group(1) or "", text)
        cleaned = _TRAILING_COMMA.sub(lambda m: m.group(1) or m.group(2), cleaned)
        return json.loads(cleaned)


def _tsc(env: _Env) -> bool:
    """Type-check the project; each error becomes `bull-fail: tsc <file>:<line>`."""
    done = _npx(env, "tsc", ["--noEmit", "-p", ".", "--pretty", "false"])
    if done.returncode == 0:
        return True
    labels = [
        f"tsc {m['file']}:{m['line']}"
        for m in (_TSC_ERROR.match(line) for line in done.stdout.splitlines())
        if m
    ]
    for label in labels or ["tsc"]:
        _fail(label)
    return False


def _vitest(env: _Env, args: Sequence[str]) -> bool:
    """`vitest run <args>` with JUnit into the results folder; failed tests become labels."""
    done = _npx(
        env,
        "vitest",
        [
            "run",
            *args,
            "--passWithNoTests",
            "--reporter=default",
            "--reporter=junit",
            f"--outputFile.junit={env.junit}",
        ],
    )
    for test_id in _failed_tests(env.junit):
        _fail(f"test {test_id}")
    return done.returncode == 0


# --- steps ---------------------------------------------------------------------------------


def _preflight(env: _Env, args: list[str]) -> int:
    _no_args("preflight", args)
    node = shutil.which("node")
    if node is None:
        print(f"`node` is not on PATH. {_NODE_HINT}")
        return 2
    if shutil.which("npm") is None:
        print(f"`npm` is not on PATH. npm comes with Node.js: {_NODE_HINT}")
        return 2
    version = _run(env, [node, "--version"], echo=False).stdout.strip()
    match = _NODE_VERSION.match(version)
    if match is None or int(match.group(1)) < _MIN_NODE:
        print(
            f"Node.js {version or '(unknown version)'} is too old: "
            f"{_MIN_NODE} or later is needed. {_NODE_HINT}"
        )
        return 2
    return 0 if _install_or_fail(env, label=False) else 2


def _install_or_fail(env: _Env, label: bool) -> bool:
    """Run `npm ci` when `_needs_install` says so; False (after printing the fix) if it failed.

    With `label`, the failure is also printed as `bull-fail: npm ci`.
    """
    if not _needs_install(env.root) or _run(env, ["npm", "ci"]).returncode == 0:
        return True
    if label:
        _fail("npm ci")
    _print_install_fix()
    return False


def _print_install_fix() -> None:
    print(
        "`npm ci` failed in the part folder: fix package.json / package-lock.json or the "
        "network, then run `npm ci` there (see `bull stack setup`)."
    )


def _prepare(env: _Env, args: list[str]) -> int:
    """`npm ci` unconditionally; 1 with the fix when it fails or `npm` can't be launched."""
    _no_args("prepare", args)
    try:
        done = _run(env, ["npm", "ci"])
    except _LaunchError as exc:
        print(exc)
        return 1
    if done.returncode == 0:
        return 0
    _print_install_fix()
    return 1


def _needs_install(root: Path) -> bool:
    """Whether `npm ci` should run: `node_modules` missing or older than the lock file.

    Freshness is judged by `node_modules/.package-lock.json` (which npm rewrites on every
    install) when it exists, else by the `node_modules` directory itself. Without
    `package.json` there is nothing to install; `setup` reports the missing file.
    """
    if not (root / "package.json").is_file():
        return False
    modules = root / "node_modules"
    if not modules.is_dir():
        return True
    lock = root / "package-lock.json"
    if not lock.is_file():
        return False
    hidden = modules / ".package-lock.json"
    installed = hidden if hidden.is_file() else modules
    return lock.stat().st_mtime > installed.stat().st_mtime


def _setup(env: _Env, args: list[str]) -> int:
    _no_args("setup", args)
    package = env.root / "package.json"
    if not package.is_file():
        _fail("package.json missing")
        print(
            "Create the app with `npm create vite@latest . -- --template react-ts` "
            "(see `bull stack setup`)."
        )
        return 1
    ok = _check_dependencies(package)
    ok = _check_tsconfig(env.root / "tsconfig.json") and ok
    if not (env.root / "vite.config.ts").is_file():
        _fail("vite.config.ts missing")
        print("Write vite.config.ts at the part root (see `bull stack setup`).")
        ok = False
    return 0 if ok else 1


def _check_dependencies(package: Path) -> bool:
    try:
        data = json.loads(package.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        _fail("package.json unreadable")
        print(f"package.json can't be read ({exc}): fix it so it parses.")
        return False
    declared: set[str] = set()
    if isinstance(data, dict):
        for key in ("devDependencies", "dependencies"):
            section = data.get(key)
            if isinstance(section, dict):
                declared.update(section)
    missing = [name for name in _DEV_DEPENDENCIES if name not in declared]
    for name in missing:
        _fail(f"dev dependency {name} missing")
    if missing:
        print(f"Run `npm install --save-dev {' '.join(missing)}` in the part folder.")
    return not missing


def _check_tsconfig(path: Path) -> bool:
    fix = 'Set "strict": true under "compilerOptions" in tsconfig.json.'
    if not path.is_file():
        _fail("tsconfig.json missing")
        print(f"Create tsconfig.json at the part root. {fix}")
        return False
    try:
        data = _read_jsonc(path)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        _fail("tsconfig.json unreadable")
        print(f"tsconfig.json can't be read ({exc}): fix it so it parses. {fix}")
        return False
    options = data.get("compilerOptions") if isinstance(data, dict) else None
    if isinstance(options, dict) and options.get("strict") is True:
        return True
    _fail("tsconfig.json not strict")
    print(fix)
    return False


def _build_test(env: _Env, args: list[str]) -> int:
    _no_args("build-test", args)
    _clear(env, _JUNIT, _COVERAGE_DIR)
    typed = _tsc(env)
    targets = [env.module_tests(env.scope)] if env.scope else [env.test_dir]
    tested = _vitest(
        env,
        [
            *targets,
            "--exclude",
            f"{env.test_dir}/{_JOURNEY}/**",
            "--coverage.enabled",
            "--coverage.provider=v8",
            "--coverage.reporter=json",
            f"--coverage.reportsDirectory={env.results / _COVERAGE_DIR}",
            f"--coverage.include={env.source_dir}/**",
        ],
    )
    return 0 if typed and tested else 1


def _build_test_fast(env: _Env, args: list[str]) -> int:
    module = _one_module("build-test-fast", args)
    _clear(env, _JUNIT)
    typed = _tsc(env)
    tested = _vitest(env, [env.module_tests(module)])
    return 0 if typed and tested else 1


def _eslint_config(env: _Env) -> Path:
    """The app's own `eslint.config.*`, else `lint/eslint.config.js` beside this file."""
    for name in _APP_ESLINT_CONFIGS:
        candidate = env.root / name
        if candidate.is_file():
            return candidate
    return Path(__file__).parent / "lint" / "eslint.config.js"


def _lint(env: _Env, args: list[str]) -> int:
    module = _one_module("lint", args)
    done = _npx(
        env,
        "eslint",
        [
            "--format",
            "json",
            "--max-warnings",
            "0",
            "--no-error-on-unmatched-pattern",
            "--config",
            str(_eslint_config(env)),
            f"{env.source_dir}/Modules/{module}",
            f"{env.test_dir}/{module}",
        ],
        echo=False,
    )
    findings = _eslint_findings(env.root, done.stdout)
    if findings is None:
        _echo(done.stdout)
        findings = []
    for file, line, text in findings:
        print(f"{file}:{line}: {text}")
    for file, line, _ in findings:
        _fail(f"lint {file}:{line}")
    if done.returncode and not findings:
        _fail("lint")
    return 1 if done.returncode or findings else 0


def _eslint_findings(root: Path, output: str) -> list[tuple[str, int, str]] | None:
    """(part-root-relative file, line, message) per ESLint message; None if not ESLint JSON."""
    try:
        data = json.loads(output)
    except ValueError:
        return None
    if not isinstance(data, list):
        return None
    findings: list[tuple[str, int, str]] = []
    for result in data:
        if not isinstance(result, dict):
            continue
        file = _relative(root, _text(result.get("filePath")))
        messages = result.get("messages")
        for message in messages if isinstance(messages, list) else []:
            if not isinstance(message, dict):
                continue
            line = message.get("line")
            rule = _text(message.get("ruleId"))
            text = _text(message.get("message"))
            findings.append(
                (
                    file,
                    line if isinstance(line, int) else 0,
                    f"{text} ({rule})" if rule else text,
                )
            )
    return findings


def _relative(root: Path, file: str) -> str:
    """`file` relative to the part root (POSIX), or as given when it lies elsewhere."""
    path = Path(file)
    for base, target in ((root, path), (root.resolve(), path.resolve())):
        try:
            return target.relative_to(base).as_posix()
        except ValueError:
            continue
    return file


def _rerun(env: _Env, args: list[str]) -> int:
    if not args:
        raise _UsageError("rerun needs at least one test id (<file>::<name>)")
    _clear(env, _JUNIT)
    files: list[str] = []
    names: list[str] = []
    for test_id in args:
        file, _, name = test_id.partition(_ID_SEPARATOR)
        if file and file not in files:
            files.append(file)
        if name:
            names.append(name)
    extra = ["-t", _name_pattern(names)] if names else []
    return 0 if _vitest(env, [*files, *extra]) else 1


def _name_pattern(names: Sequence[str]) -> str:
    """A `-t` regex matching any of the JUnit test names.

    JUnit joins describe blocks with ` > `, and Vitest 5 matches `-t` against the full name
    joined the same way, so the names are kept as they are. Only JavaScript's regex
    metacharacters are escaped (Python's `re.escape` also escapes spaces, which a `u`-flag
    JavaScript regex rejects).
    """
    return "|".join(_JS_REGEX_SPECIAL.sub(r"\\\g<0>", name) for name in names)


def _api_url(env: _Env) -> dict[str, str]:
    """`BULL_API_URL` from the consumed service part's `BULL_URL_<PART>` (empty if none).

    With several service parts running, the first by name is used; this part's own URL, if
    bull ever set one, is never taken as the service.
    """
    own = _URL_PREFIX + env.part.upper()
    urls = sorted(
        (key, value)
        for key, value in os.environ.items()
        if key.startswith(_URL_PREFIX) and key != own and value
    )
    return {_API_URL: urls[0][1]} if urls else {}


def _journeys(env: _Env, args: list[str]) -> int:
    _no_args("journeys", args)
    # `bull gates --journeys` runs no preflight, so install here as preflight would.
    if not _install_or_fail(env, label=True):
        return 2
    extra = _api_url(env)
    if _npx(env, "vite", ["build"], extra).returncode != 0:
        _fail("vite build")
        return 1
    done = _npx(
        env,
        "playwright",
        [
            "test",
            f"{env.test_dir}/{_JOURNEY}",
            "--project=chromium",
            "--trace=retain-on-failure",
            f"--output={env.results / _PLAYWRIGHT_DIR}",
        ],
        extra,
    )
    return 0 if done.returncode == 0 else 1


def _dev(env: _Env, args: list[str]) -> int:
    """Vite's dev server on mocks; its output goes straight to the terminal."""
    _no_args("dev", args)
    argv = [_executable("npx"), "--no-install", "vite"]
    try:
        return subprocess.run(
            argv,
            cwd=env.root,
            env={**os.environ, "VITE_BULL_MOCKS": "1"},
            check=False,
        ).returncode
    except OSError as exc:
        raise _LaunchError(
            f"could not run `npx` ({exc.strerror or exc}): {_NODE_HINT}"
        ) from exc
    except KeyboardInterrupt:
        return 130


def _no_args(step: str, args: list[str]) -> None:
    if args:
        raise _UsageError(f"{step} takes no arguments")


def _one_module(step: str, args: list[str]) -> str:
    if len(args) != 1 or not args[0]:
        raise _UsageError(f"{step} needs exactly one module name")
    return args[0]


_STEPS: dict[str, Callable[[_Env, list[str]], int]] = {
    "preflight": _preflight,
    "prepare": _prepare,
    "setup": _setup,
    "build-test": _build_test,
    "build-test-fast": _build_test_fast,
    "lint": _lint,
    "rerun": _rerun,
    "journeys": _journeys,
    "dev": _dev,
}


def main(argv: Sequence[str]) -> int:
    """Run one gate step; returns its exit code (2 with a usage line on bad arguments)."""
    if not argv or argv[0] not in _STEPS:
        print(_USAGE)
        return 2
    step, args = argv[0], list(argv[1:])
    try:
        return _STEPS[step](_Env.load(), args)
    except _UsageError as exc:
        print(f"{exc}\n{_USAGE}")
        return 2
    except _LaunchError as exc:
        print(exc)
        return 2


# coverage-exempt-begin: __main__ guard
if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
# coverage-exempt-end
