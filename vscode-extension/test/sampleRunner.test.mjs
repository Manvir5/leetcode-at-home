import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { describe, it, before, after } from "node:test";
import {
  buildLineDiff,
  computeTimeoutMs,
  normalizeOutput,
  runPythonSample,
} from "../out/sampleRunner.js";

describe("normalizeOutput", () => {
  it("normalizes CRLF, trailing spaces, and trailing blank lines", () => {
    assert.equal(normalizeOutput("YES  \r\nNO\t \r\n\r\n"), "YES\nNO");
  });

  it("preserves internal blank lines and leading indentation", () => {
    assert.equal(normalizeOutput("  a\n\nb  \n"), "  a\n\nb");
  });
});

describe("buildLineDiff", () => {
  it("flags only mismatched lines across different line counts", () => {
    const diff = buildLineDiff("32\n8\n96", "32\n10\n96\nextra");
    assert.equal(diff.length, 4);
    assert.deepEqual(diff[0], { lineNumber: 1, expected: "32", actual: "32", match: true });
    assert.deepEqual(diff[1], { lineNumber: 2, expected: "8", actual: "10", match: false });
    assert.deepEqual(diff[2], { lineNumber: 3, expected: "96", actual: "96", match: true });
    assert.deepEqual(diff[3], { lineNumber: 4, expected: null, actual: "extra", match: false });
  });
});

describe("computeTimeoutMs", () => {
  it("adds Python headroom over the problem time limit", () => {
    assert.equal(computeTimeoutMs(1), 3000);
    assert.equal(computeTimeoutMs(2), 3500);
    assert.equal(computeTimeoutMs(null), 3500);
  });
});

describe("runPythonSample", () => {
  let tmpDir;

  before(() => {
    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "cf-tutor-runner-"));
  });

  after(() => {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });

  it("passes a 2055/A multi-test-case (5-to-5) solution", async () => {
    const script = path.join(tmpDir, "two_frogs.py");
    fs.writeFileSync(
      script,
      [
        "import sys",
        "data = sys.stdin.read().split()",
        "t = int(data[0])",
        "idx = 1",
        "out = []",
        "for _ in range(t):",
        "    n, a, b = map(int, data[idx:idx+3]); idx += 3",
        "    out.append('YES' if abs(a - b) % 2 == 0 else 'NO')",
        "print('\\n'.join(out))",
      ].join("\n")
    );

    const res = await runPythonSample({
      pythonPath: "python3",
      filePath: script,
      input: "5\n2 1 2\n3 3 1\n4 2 3\n5 2 4\n7 6 2",
      expectedOutput: "NO\nYES\nNO\nYES\nYES",
      timeoutMs: 3000,
    });

    assert.equal(res.verdict, "pass");
    assert.equal(res.exitCode, 0);
    assert.equal(res.diff, undefined);
  });

  it("passes a 2056/A variable-line multi-test-case (15-to-3) solution", async () => {
    const script = path.join(tmpDir, "shape_perimeter.py");
    fs.writeFileSync(
      script,
      [
        "import sys",
        "it = iter(sys.stdin.read().split())",
        "t = int(next(it))",
        "out = []",
        "for _ in range(t):",
        "    n, m = int(next(it)), int(next(it))",
        "    xs, ys = [], []",
        "    for _ in range(n):",
        "        xs.append(int(next(it))); ys.append(int(next(it)))",
        "    width = sum(xs[1:]) + m",
        "    height = sum(ys[1:]) + m",
        "    out.append(str(2 * (width + height)))",
        "print('\\n'.join(out))",
      ].join("\n")
    );

    const res = await runPythonSample({
      pythonPath: "python3",
      filePath: script,
      input: "3\n4 3\n1 1\n2 2\n2 1\n1 2\n1 2\n1 1\n6 7\n3 6\n1 1\n3 1\n6 6\n5 4\n6 1",
      expectedOutput: "32\n8\n96",
      timeoutMs: 3000,
    });

    assert.equal(res.verdict, "pass");
    assert.equal(res.exitCode, 0);
  });

  it("reports fail with exact line diff on wrong answer", async () => {
    const script = path.join(tmpDir, "wrong.py");
    fs.writeFileSync(script, "print('32\\n9\\n96')\n");

    const res = await runPythonSample({
      pythonPath: "python3",
      filePath: script,
      input: "3\n",
      expectedOutput: "32\n8\n96",
      timeoutMs: 3000,
    });

    assert.equal(res.verdict, "fail");
    assert.ok(res.diff);
    assert.equal(res.diff[0].match, true);
    assert.equal(res.diff[1].match, false);
    assert.equal(res.diff[1].expected, "8");
    assert.equal(res.diff[1].actual, "9");
  });

  it("reports error with stderr on runtime exception", async () => {
    const script = path.join(tmpDir, "crash.py");
    fs.writeFileSync(script, "1 / 0\n");

    const res = await runPythonSample({
      pythonPath: "python3",
      filePath: script,
      input: "",
      expectedOutput: "0",
      timeoutMs: 3000,
    });

    assert.equal(res.verdict, "error");
    assert.notEqual(res.exitCode, 0);
    assert.match(res.stderr, /ZeroDivisionError/);
  });

  it("kills infinite loops and reports tle", async () => {
    const script = path.join(tmpDir, "loop.py");
    fs.writeFileSync(script, "while True:\n    pass\n");

    const res = await runPythonSample({
      pythonPath: "python3",
      filePath: script,
      input: "",
      expectedOutput: "",
      timeoutMs: 300,
    });

    assert.equal(res.verdict, "tle");
    assert.match(res.errorMessage || "", /Timed out/);
  });

  it("returns a helpful error when pythonPath does not exist", async () => {
    const script = path.join(tmpDir, "noop.py");
    fs.writeFileSync(script, "print(1)\n");

    const res = await runPythonSample({
      pythonPath: "definitely-not-a-real-python-binary-xyz",
      filePath: script,
      input: "",
      expectedOutput: "1",
      timeoutMs: 1000,
    });

    assert.equal(res.verdict, "error");
    assert.match(res.errorMessage || "", /codeforcesTutor\.pythonPath/);
  });
});
