"""Shared test plumbing: per-module environment and unittest adapters for the script-style suites.

Not a test module (the name does not match test*.py). Each test file must pass both alone
(`python3 tests/test_x.py`, as CI runs it) and inside one process with every other file
(`python3 -m unittest discover -s tests`). Two things break the second case:

* environment set at import time. Discovery imports every module before any test runs, so the
  last module to set FILM_EDITOR_HOME or FILM_EDITOR_STORAGE_POLICY wins for all of them. A module
  declares its environment with ModuleEnv instead; it is applied in setUpModule (or at the start of
  the script's main()) and restored in tearDownModule.
* script-style suites (a CASES list and a main()) have no TestCase, so discovery ran none of their
  cases. cases_testcase() and main_testcase() expose them to unittest without changing how the
  script itself runs.
"""
import os
import tempfile
import unittest

UNSET = object()


class ModuleEnv:
    """Environment variables a test module needs while its tests run. None removes a variable."""

    def __init__(self, **values):
        self.values = values
        self._saved = None

    @classmethod
    def temp_home(cls, prefix="film-editor-test-home-", **values):
        """A fresh FILM_EDITOR_HOME (never the real journal) plus any other variables."""
        return cls(FILM_EDITOR_HOME=tempfile.mkdtemp(prefix=prefix), **values)

    def __getitem__(self, key):
        return self.values[key]

    def apply(self):
        if self._saved is not None:
            return
        self._saved = {k: os.environ.get(k, UNSET) for k in self.values}
        for k, v in self.values.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = str(v)

    def restore(self):
        if self._saved is None:
            return
        for k, v in self._saved.items():
            if v is UNSET:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._saved = None

    def install(self, namespace):
        """Define setUpModule/tearDownModule in a test module's namespace (pass globals())."""
        namespace["setUpModule"] = self.apply
        namespace["tearDownModule"] = self.restore


def cases_testcase(module_name, cases, skip_exc, name="ScriptCases"):
    """A TestCase with one test per @case function, so discovery runs a script-style suite.
    skip_exc (the suite's own Skip) becomes a unittest skip. The class carries module_name as its
    module, so that module's setUpModule/tearDownModule wrap it."""
    def make(fn):
        def test(self):
            try:
                fn()
            except skip_exc as why:
                self.skipTest(str(why))
        test.__doc__ = fn.__doc__
        return test

    # numbered so unittest's alphabetical method order is the suite's own definition order, as main() runs it
    body = {}
    for i, fn in enumerate(cases):
        t = make(fn)
        t.__name__ = f"test_{i:03d}_{fn.__name__}"
        body[t.__name__] = t
    body["__module__"] = module_name
    return type(name, (unittest.TestCase,), body)


def main_testcase(module_name, main, name="ScriptMain"):
    """A TestCase that runs a monolithic script main() and expects exit status 0."""
    def test_main(self):
        rc = main()
        self.assertTrue(rc == 0 and rc is not False, f"main() returned {rc!r}")

    return type(name, (unittest.TestCase,), {"__module__": module_name, "test_main": test_main})
