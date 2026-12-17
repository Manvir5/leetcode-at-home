import { spawn } from "node:child_process";
import * as path from "node:path";

export type SampleVerdict = "pass" | "fail" | "tle" | "error";

export interface DiffLine {
  lineNumber: number;
  expected: string | null;
  actual: string | null;
  match: boolean;
}

export interface SampleRunResult {
  verdict: SampleVerdict;
  durationMs: number;
  actualOutput: string;
  stderr: string;
  exitCode: number | null;
  errorMessage?: string;
  diff?: DiffLine[];
  truncated?: boolean;
}

export interface RunPythonSampleOptions {
  pythonPath: string;
  filePath: string;
  input: string;
  expectedOutput: string;
  timeoutMs: number;
  maxOutputBytes?: number;
}

const DEFAULT_MAX_OUTPUT_BYTES = 256 * 1024;

/**
 * Normalize stdout/expected output using standard Codeforces whitespace rules:
 * convert CRLF/CR to LF, strip trailing spaces/tabs per line, and drop trailing blank lines.
 */
export function normalizeOutput(raw: string): string {
  const lines = raw
    .replace(/\r\n/g, "\n")
    .replace(/\r/g, "\n")
    .split("\n")
    .map((line) => line.replace(/[ \t]+$/, ""));

  while (lines.length > 0 && lines[lines.length - 1] === "") {
    lines.pop();
  }
  return lines.join("\n");
}

/**
 * Compute a line-by-line comparison between normalized expected and actual output.
 */
export function buildLineDiff(expectedRaw: string, actualRaw: string): DiffLine[] {
  const normExpected = normalizeOutput(expectedRaw);
  const normActual = normalizeOutput(actualRaw);
  const expLines = normExpected === "" ? [] : normExpected.split("\n");
  const actLines = normActual === "" ? [] : normActual.split("\n");
  const count = Math.max(expLines.length, actLines.length);

  const diff: DiffLine[] = [];
  for (let i = 0; i < count; i++) {
    const exp = i < expLines.length ? expLines[i] : null;
    const act = i < actLines.length ? actLines[i] : null;
    diff.push({
      lineNumber: i + 1,
      expected: exp,
      actual: act,
      match: exp === act,
    });
  }
  return diff;
}

/**
 * Compute a safe host timeout in ms from a problem's time limit (in seconds).
 * Gives Python startup headroom while killing infinite loops promptly.
 */
export function computeTimeoutMs(timeLimitSeconds: number | null): number {
  const baseSec =
    typeof timeLimitSeconds === "number" && Number.isFinite(timeLimitSeconds) && timeLimitSeconds > 0
      ? timeLimitSeconds
      : 2;
  return Math.max(Math.round(baseSec * 1000) + 1500, 3000);
}

/**
 * Run a Python solution file once, piping the full example input to stdin and
 * comparing full stdout against expectedOutput.
 */
export function runPythonSample(options: RunPythonSampleOptions): Promise<SampleRunResult> {
  const {
    pythonPath,
    filePath,
    input,
    expectedOutput,
    timeoutMs,
    maxOutputBytes = DEFAULT_MAX_OUTPUT_BYTES,
  } = options;

  return new Promise((resolve) => {
    const startedAt = Date.now();
    let settled = false;
    let timedOut = false;
    let stdoutBytes = 0;
    let stderrBytes = 0;
    let truncated = false;
    const stdoutChunks: Buffer[] = [];
    const stderrChunks: Buffer[] = [];

    const finish = (result: SampleRunResult) => {
      if (settled) return;
      settled = true;
      resolve(result);
    };

    const child = spawn(pythonPath, [filePath], {
      cwd: path.dirname(filePath),
      stdio: ["pipe", "pipe", "pipe"],
    });

    const timer = setTimeout(() => {
      timedOut = true;
      try {
        child.kill("SIGKILL");
      } catch {
        // Process may already have exited.
      }
    }, timeoutMs);

    child.stdout.on("data", (chunk: Buffer) => {
      if (stdoutBytes >= maxOutputBytes) {
        truncated = true;
        return;
      }
      const remaining = maxOutputBytes - stdoutBytes;
      const slice = chunk.length > remaining ? chunk.subarray(0, remaining) : chunk;
      if (slice.length < chunk.length) {
        truncated = true;
      }
      stdoutChunks.push(slice);
      stdoutBytes += slice.length;
    });

    child.stderr.on("data", (chunk: Buffer) => {
      if (stderrBytes >= maxOutputBytes) {
        truncated = true;
        return;
      }
      const remaining = maxOutputBytes - stderrBytes;
      const slice = chunk.length > remaining ? chunk.subarray(0, remaining) : chunk;
      if (slice.length < chunk.length) {
        truncated = true;
      }
      stderrChunks.push(slice);
      stderrBytes += slice.length;
    });

    child.on("error", (err: NodeJS.ErrnoException) => {
      clearTimeout(timer);
      const durationMs = Date.now() - startedAt;
      const message =
        err.code === "ENOENT"
          ? `Could not find "${pythonPath}". Install Python 3 or update the "codeforcesTutor.pythonPath" setting.`
          : `Failed to start "${pythonPath}": ${err.message}`;
      finish({
        verdict: "error",
        durationMs,
        actualOutput: "",
        stderr: "",
        exitCode: null,
        errorMessage: message,
      });
    });

    // Guard against EPIPE if the child exits before reading all stdin.
    child.stdin.on("error", () => {});

    const normalizedInput =
      input.length > 0 && !input.endsWith("\n") ? `${input}\n` : input;
    child.stdin.end(normalizedInput, "utf8");

    child.on("close", (code) => {
      clearTimeout(timer);
      const durationMs = Date.now() - startedAt;
      const actualOutput = Buffer.concat(stdoutChunks).toString("utf8");
      const stderr = Buffer.concat(stderrChunks).toString("utf8").trimEnd();

      if (timedOut) {
        finish({
          verdict: "tle",
          durationMs,
          actualOutput,
          stderr,
          exitCode: code,
          errorMessage: `Timed out after ${(timeoutMs / 1000).toFixed(1)}s (possible infinite loop or slow solution).`,
          truncated: truncated || undefined,
        });
        return;
      }

      if (code !== 0) {
        finish({
          verdict: "error",
          durationMs,
          actualOutput,
          stderr,
          exitCode: code,
          errorMessage: `Process exited with code ${code ?? "unknown"}.`,
          truncated: truncated || undefined,
        });
        return;
      }

      const normExpected = normalizeOutput(expectedOutput);
      const normActual = normalizeOutput(actualOutput);
      const passed = !truncated && normActual === normExpected;

      finish({
        verdict: passed ? "pass" : "fail",
        durationMs,
        actualOutput,
        stderr,
        exitCode: code,
        diff: passed ? undefined : buildLineDiff(expectedOutput, actualOutput),
        truncated: truncated || undefined,
      });
    });
  });
}
