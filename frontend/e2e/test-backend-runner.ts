import * as child_process from "child_process";
import * as crypto from "crypto";
import * as fs from "fs";
import * as net from "net";
import * as os from "os";
import * as path from "path";

export class BackendStartupError extends Error {
  constructor(message: string, readonly causeError?: unknown) {
    super(message);
    this.name = "BackendStartupError";
  }
}

export class BackendIdentityError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "BackendIdentityError";
  }
}

export class PortBindingConflictError extends Error {
  constructor(message: string, readonly attempts: number) {
    super(message);
    this.name = "PortBindingConflictError";
  }
}

export class StorageCleanupError extends Error {
  constructor(
    message: string,
    readonly affectedPath?: string,
    readonly causeError?: unknown,
  ) {
    super(message);
    this.name = "StorageCleanupError";
  }
}

export class PathTraversalError extends StorageCleanupError {
  constructor(message: string, affectedPath?: string) {
    super(message, affectedPath);
    this.name = "PathTraversalError";
  }
}

export class DatabaseCleanupError extends Error {
  constructor(message: string, readonly causeError?: unknown) {
    super(message);
    this.name = "DatabaseCleanupError";
  }
}

export class ShutdownError extends Error {
  constructor(message: string, readonly causeError?: unknown) {
    super(message);
    this.name = "ShutdownError";
  }
}

export interface TestBackendConfig {
  testRunId: string;
  databaseUrl: string;
  dbPath: string;
  storageRoot: string;
  tempRoot: string;
  port: number;
  backendDir: string;
  pythonExecutable: string;
}

export interface BackendDiagnostics {
  test_run_id: string;
  pid: number;
  ppid?: number;
  database_dialect: string;
  database_identity: string;
  storage_identity: string;
  alembic_revision: string | null;
}

export interface TestBackendProcess {
  process: child_process.ChildProcess;
  pid: number;
  launcherPid: number;
  config: TestBackendConfig;
  dbPath: string;
  storageRoot: string;
  expectedDatabaseIdentity: string;
  expectedStorageIdentity: string;
  diagnostics: BackendDiagnostics;
  cleanupListeners: () => void;
}

export interface TestFrontendProcess {
  process: child_process.ChildProcess;
  pid: number;
  port: number;
  baseUrl: string;
  backendPort: number;
  distDirPath: string;
  restoreEnv: () => void;
  cleanupListeners: () => void;
}

export interface StartTestBackendOptions {
  maxPortAttempts?: number;
  startupTimeoutMs?: number;
  pollIntervalMs?: number;
  skipDbInit?: boolean;
  portSelector?: (attempt: number) => Promise<number>;
  spawnBackendProcess?: (
    port: number,
    config: TestBackendConfig,
    env: NodeJS.ProcessEnv,
  ) => child_process.ChildProcess;
}

export interface StartTestFrontendOptions {
  backendPort: number;
  testRunId: string;
  frontendDir?: string;
  maxPortAttempts?: number;
  startupTimeoutMs?: number;
  expectedBackendPid?: number;
  expectedDatabaseIdentity?: string;
  expectedStorageIdentity?: string;
}

export interface TrackedDatabaseResources {
  contractIds: number[];
  versionIds: number[];
  assessmentIds: number[];
  findingIds: number[];
  extractionIds: number[];
  analysisIds: number[];
  structureIds: number[];
  normalizationIds: number[];
  clauseIds: number[];
  qualityAssessmentIds: number[];
  warningIds: number[];
  riskReviewEventIds: number[];
  clauseReviewEventIds: number[];
}

export interface StorageCleanupResult {
  deletedCount: number;
  missingCount: number;
  remainingCount: number;
  storageRootRemoved: boolean;
}

export interface DatabaseCleanupResult {
  deletedRows: number;
  verifiedTables: string[];
}

export function createEmptyTrackedResources(): TrackedDatabaseResources & { storageKeys: string[] } {
  return {
    contractIds: [],
    versionIds: [],
    assessmentIds: [],
    findingIds: [],
    extractionIds: [],
    analysisIds: [],
    structureIds: [],
    normalizationIds: [],
    clauseIds: [],
    qualityAssessmentIds: [],
    warningIds: [],
    riskReviewEventIds: [],
    clauseReviewEventIds: [],
    storageKeys: [],
  };
}

export function generateTestRunId(): string {
  return `run_${Date.now()}_${crypto.randomBytes(6).toString("hex")}`;
}

export function computeCanonicalPathIdentity(prefix: "sqlite" | "dir", targetPath: string): string {
  const resolved = fs.existsSync(targetPath)
    ? fs.realpathSync.native(targetPath)
    : path.resolve(targetPath);
  let normalized = resolved.replace(/\\/g, "/");
  if (process.platform === "win32") {
    normalized = normalized.toLowerCase();
  }
  const digest = crypto.createHash("sha256").update(normalized, "utf8").digest("hex");
  return `${prefix}:sha256:${digest}`;
}

export function createTestBackendConfig(options?: {
  baseTempDir?: string;
  port?: number;
  testRunId?: string;
}): TestBackendConfig {
  const testRunId = options?.testRunId ?? generateTestRunId();
  const backendDir = path.resolve(__dirname, "..", "..", "backend");
  const baseDir = options?.baseTempDir ?? os.tmpdir();
  const tempRoot = path.join(baseDir, `contract-intel-e2e-${testRunId}`);
  const dbPath = path.join(tempRoot, `${testRunId}.db`);
  const storageRoot = path.join(tempRoot, "storage");

  fs.mkdirSync(storageRoot, { recursive: true });

  const projectRoot = path.resolve(__dirname, "..", "..");
  const pythonExecutable =
    process.platform === "win32"
      ? path.join(projectRoot, ".venv", "Scripts", "python.exe")
      : path.join(projectRoot, ".venv", "bin", "python");

  return {
    testRunId,
    databaseUrl: `sqlite:///${dbPath.replace(/\\/g, "/")}`,
    dbPath,
    storageRoot,
    tempRoot,
    port: options?.port ?? 0,
    backendDir,
    pythonExecutable,
  };
}

export async function allocateEphemeralPort(host = "127.0.0.1"): Promise<number> {
  return new Promise<number>((resolve, reject) => {
    const server = net.createServer();
    server.once("error", (err) => {
      reject(err);
    });
    server.once("listening", () => {
      const address = server.address();
      if (!address || typeof address === "string") {
        server.close(() => reject(new Error("Failed to obtain ephemeral port address.")));
        return;
      }
      const assignedPort = address.port;
      server.close((closeErr) => {
        if (closeErr) reject(closeErr);
        else resolve(assignedPort);
      });
    });
    server.listen(0, host);
  });
}

export function isPortBindingConflict(outputText: string): boolean {
  const normalized = outputText.toLowerCase();
  return (
    normalized.includes("winerror 10048") ||
    normalized.includes("errno 10048") ||
    normalized.includes("wsaeaddrinuse") ||
    normalized.includes("only one usage of each socket address") ||
    normalized.includes("errno 98") ||
    normalized.includes("eaddrinuse") ||
    normalized.includes("address already in use") ||
    normalized.includes("error while attempting to bind on address")
  );
}

export async function verifyTcpPortListening(
  port: number,
  host = "127.0.0.1",
  timeoutMs = 2000,
): Promise<void> {
  await new Promise<void>((resolve, reject) => {
    const socket = net.createConnection({ host, port });
    const timer = setTimeout(() => {
      socket.destroy();
      reject(new Error(`Timed out verifying TCP listener on ${host}:${port}`));
    }, timeoutMs);

    socket.once("connect", () => {
      clearTimeout(timer);
      socket.end();
      socket.destroy();
      resolve();
    });
    socket.once("error", (err) => {
      clearTimeout(timer);
      socket.destroy();
      reject(err);
    });
  });
}

export function isProcessRunning(pid: number): boolean {
  if (!Number.isInteger(pid) || pid <= 0) {
    return false;
  }
  try {
    process.kill(pid, 0);
    return true;
  } catch (err) {
    const code = (err as NodeJS.ErrnoException).code;
    if (code === "ESRCH") {
      return false;
    }
    if (code === "EPERM") {
      return true;
    }
    return false;
  }
}

export async function initializeTestDatabase(
  config: TestBackendConfig,
): Promise<{ alembicRevision: string }> {
  const pythonExecutable = config.pythonExecutable;
  const initScript = `
import sys
sys.path.insert(0, ${JSON.stringify(config.backendDir)})

from alembic.config import Config
from alembic import command
from sqlalchemy import create_engine, text

alembic_cfg = Config(${JSON.stringify(path.join(config.backendDir, "alembic.ini"))})
alembic_cfg.set_main_option("sqlalchemy.url", ${JSON.stringify(config.databaseUrl)})
command.upgrade(alembic_cfg, "head")

engine = create_engine(${JSON.stringify(config.databaseUrl)})
try:
    with engine.connect() as conn:
        rev = conn.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).scalar()
        print(f"ALEMBIC_REVISION={rev}")
finally:
    engine.dispose()
`;

  fs.mkdirSync(path.dirname(config.dbPath), { recursive: true });
  const initScriptPath = path.join(path.dirname(config.dbPath), `init_test_db_${config.testRunId}.py`);
  fs.writeFileSync(initScriptPath, initScript, "utf8");

  try {
    const stdout = await new Promise<string>((resolve, reject) => {
      const initProcess = child_process.spawn(pythonExecutable, [initScriptPath], {
        cwd: config.backendDir,
        env: {
          ...process.env,
          ENVIRONMENT: "test",
          DATABASE_URL: config.databaseUrl,
          CONTRACT_STORAGE_PATH: config.storageRoot,
          PYTHONPATH: config.backendDir,
        },
        stdio: ["ignore", "pipe", "pipe"],
      });

      let out = "";
      let err = "";
      initProcess.stdout?.on("data", (data: Buffer) => {
        out += data.toString();
      });
      initProcess.stderr?.on("data", (data: Buffer) => {
        err += data.toString();
      });
      initProcess.once("error", (spawnErr) => {
        reject(new BackendStartupError(`Failed to spawn DB init process: ${spawnErr.message}`, spawnErr));
      });
      initProcess.once("exit", (code) => {
        if (code === 0) {
          resolve(out);
        } else {
          reject(
            new BackendStartupError(
              `Database initialization failed with exit code ${code}: ${err || out}`,
            ),
          );
        }
      });
    });

    const match = /ALEMBIC_REVISION=([^\r\n]+)/.exec(stdout);
    const alembicRevision = match?.[1]?.trim() || "";
    if (alembicRevision !== "0012_risk_intelligence") {
      throw new BackendStartupError(
        `Unexpected Alembic revision after initialization: expected '0012_risk_intelligence', got '${alembicRevision}'`,
      );
    }
    return { alembicRevision };
  } finally {
    try {
      if (fs.existsSync(initScriptPath)) {
        fs.unlinkSync(initScriptPath);
      }
    } catch {
      // Best-effort removal of init helper script
    }
  }
}

export async function terminateChildProcess(
  child: child_process.ChildProcess,
  options?: {
    gracefulTimeoutMs?: number;
    forceTimeoutMs?: number;
    cleanupListeners?: () => void;
    extraPids?: number[];
  },
): Promise<void> {
  const gracefulTimeoutMs = options?.gracefulTimeoutMs ?? 4000;
  const forceTimeoutMs = options?.forceTimeoutMs ?? 3000;
  const pid = child.pid;
  const allPids = Array.from(
    new Set([pid, ...(options?.extraPids ?? [])].filter((p): p is number => typeof p === "number" && p > 0)),
  );

  const closeStreams = () => {
    try {
      options?.cleanupListeners?.();
    } catch {
      // ignore listener cleanup errors
    }
    try {
      child.stdout?.removeAllListeners();
      child.stdout?.destroy();
    } catch {
      // ignore
    }
    try {
      child.stderr?.removeAllListeners();
      child.stderr?.destroy();
    } catch {
      // ignore
    }
    try {
      child.stdin?.destroy();
    } catch {
      // ignore
    }
  };

  const anyExtraAlive = () =>
    allPids.some((candidatePid) => candidatePid !== pid && isProcessRunning(candidatePid));

  try {
    const alreadyExited = child.exitCode !== null || child.signalCode !== null;
    if (!alreadyExited || anyExtraAlive()) {
      const waitForExit = (timeoutMs: number): Promise<boolean> =>
        new Promise<boolean>((resolve) => {
          if ((child.exitCode !== null || child.signalCode !== null) && !anyExtraAlive()) {
            resolve(true);
            return;
          }
          let settled = false;
          const finish = (value: boolean) => {
            if (!settled) {
              settled = true;
              clearTimeout(timer);
              clearInterval(poll);
              child.removeListener("exit", onExit);
              resolve(value);
            }
          };
          const onExit = () => {
            if (!anyExtraAlive()) {
              finish(true);
            }
          };
          const poll = setInterval(() => {
            if ((child.exitCode !== null || child.signalCode !== null) && !anyExtraAlive()) {
              finish(true);
            }
          }, 100);
          const timer = setTimeout(() => {
            finish((child.exitCode !== null || child.signalCode !== null) && !anyExtraAlive());
          }, timeoutMs);
          child.once("exit", onExit);
        });

      // Terminate child server processes (e.g., Windows venvlauncher child) first, then launcher
      for (const extraPid of options?.extraPids ?? []) {
        if (extraPid && extraPid !== pid && isProcessRunning(extraPid)) {
          try {
            process.kill(extraPid, "SIGTERM");
          } catch {
            // Process may already have exited
          }
        }
      }
      if (!alreadyExited) {
        try {
          child.kill("SIGTERM");
        } catch {
          // Process may already have exited
        }
      }

      const exitedGracefully = await waitForExit(gracefulTimeoutMs);
      if (!exitedGracefully) {
        for (const extraPid of options?.extraPids ?? []) {
          if (extraPid && extraPid !== pid && isProcessRunning(extraPid)) {
            try {
              process.kill(extraPid, "SIGKILL");
            } catch {
              // ignore
            }
          }
        }
        if (child.exitCode === null && child.signalCode === null) {
          try {
            child.kill("SIGKILL");
          } catch {
            // Process may have exited
          }
        }
        let exitedAfterSigkill = await waitForExit(forceTimeoutMs);
        if (!exitedAfterSigkill && process.platform === "win32") {
          for (const targetPid of allPids) {
            if (isProcessRunning(targetPid)) {
              try {
                child_process.spawnSync("taskkill", ["/PID", String(targetPid), "/T", "/F"], {
                  stdio: "ignore",
                  timeout: 3000,
                });
              } catch {
                // ignore
              }
            }
          }
          exitedAfterSigkill = await waitForExit(1500);
        }
        const stillAlive = allPids.filter((targetPid) => isProcessRunning(targetPid));
        if (!exitedAfterSigkill && stillAlive.length > 0) {
          throw new ShutdownError(
            `Child process PID(s) [${stillAlive.join(", ")}] did not terminate after SIGKILL.`,
          );
        }
      }
    }

    const remainingAlive = allPids.filter((targetPid) => isProcessRunning(targetPid));
    if (remainingAlive.length > 0) {
      throw new ShutdownError(
        `Child process PID(s) [${remainingAlive.join(", ")}] still running after shutdown.`,
      );
    }
  } finally {
    closeStreams();
  }
}

class RetryablePortConflict extends Error {
  constructor(
    readonly port: number,
    readonly details: string,
  ) {
    super(`Port ${port} binding conflict: ${details}`);
  }
}

function validateDiagnosticsPayload(
  raw: unknown,
  expected: {
    childPid: number;
    testRunId: string;
    expectedDatabaseIdentity: string;
    expectedStorageIdentity: string;
  },
): BackendDiagnostics {
  if (typeof raw !== "object" || raw === null) {
    throw new BackendIdentityError("Diagnostics response is not a JSON object.");
  }

  const data = raw as Partial<BackendDiagnostics>;
  const directPidMatch = typeof data.pid === "number" && data.pid === expected.childPid;
  const windowsVenvLauncherChildMatch =
    process.platform === "win32" &&
    typeof data.pid === "number" &&
    typeof data.ppid === "number" &&
    data.ppid === expected.childPid &&
    isProcessRunning(data.pid);

  if (!directPidMatch && !windowsVenvLauncherChildMatch) {
    throw new BackendIdentityError(
      `Backend process identity mismatch: expected PID ${expected.childPid} (or direct Windows venv child with ppid ${expected.childPid}), got pid=${String(data.pid)}, ppid=${String(data.ppid)}.`,
    );
  }
  if (typeof data.test_run_id !== "string" || data.test_run_id !== expected.testRunId) {
    throw new BackendIdentityError(
      `Backend test-run identifier mismatch: expected '${expected.testRunId}', got '${String(data.test_run_id)}'.`,
    );
  }
  if (
    typeof data.database_identity !== "string" ||
    data.database_identity !== expected.expectedDatabaseIdentity
  ) {
    throw new BackendIdentityError(
      `Backend database identity mismatch: expected '${expected.expectedDatabaseIdentity}', got '${String(data.database_identity)}'.`,
    );
  }
  if (
    typeof data.storage_identity !== "string" ||
    data.storage_identity !== expected.expectedStorageIdentity
  ) {
    throw new BackendIdentityError(
      `Backend storage identity mismatch: expected '${expected.expectedStorageIdentity}', got '${String(data.storage_identity)}'.`,
    );
  }

  return data as BackendDiagnostics;
}

async function waitForVerifiedBackendReady(
  child: child_process.ChildProcess,
  port: number,
  expected: {
    testRunId: string;
    expectedDatabaseIdentity: string;
    expectedStorageIdentity: string;
  },
  state: {
    getExited: () => boolean;
    getExitInfo: () => string;
    getStderr: () => string;
    getStderrAtExit: () => string | null;
    getSpawnError: () => Error | null;
    onObservedServerPid: (pid: number) => void;
  },
  timeoutMs: number,
  pollIntervalMs: number,
): Promise<BackendDiagnostics> {
  const startTime = Date.now();
  const diagnosticsUrl = `http://127.0.0.1:${port}/api/__test/diagnostics`;

  // Helper to check for port conflict in current stderr
  const checkPortConflict = (): string | null => {
    // Use stderr captured at exit if process has exited, otherwise use current stderr
    const stderrText = state.getExited() 
      ? (state.getStderrAtExit() || "").trim()
      : state.getStderr().trim();
    if (isPortBindingConflict(stderrText)) {
      return stderrText || state.getExitInfo();
    }
    return null;
  };

  // Helper to wait for process to either exit or become ready, with aggressive stderr checking
  const checkForPortConflictAndExit = async (): Promise<BackendDiagnostics | null> => {
    // Check for port conflict in current stderr
    const conflict = checkPortConflict();
    if (conflict) {
      throw new RetryablePortConflict(port, conflict);
    }

    // Check if process exited
    if (state.getExited()) {
      // Small delay to allow stderr to fully populate after process exit
      await new Promise((resolve) => setTimeout(resolve, 50));
      const conflict = checkPortConflict();
      if (conflict) {
        throw new RetryablePortConflict(port, conflict);
      }
      const stderrText = (state.getStderrAtExit() || state.getStderr() || "").trim();
      throw new BackendStartupError(
        `Child backend exited during startup (${state.getExitInfo()}). ${stderrText ? `stderr: ${stderrText}` : ""}`,
      );
    }
    return null;
  };

  // Immediate check after spawn (no delay)
  const immediateConflict = checkPortConflict();
  if (immediateConflict) {
    throw new RetryablePortConflict(port, immediateConflict);
  }
  if (state.getExited()) {
    await new Promise((resolve) => setTimeout(resolve, 100));
    const conflict = checkPortConflict();
    if (conflict) {
      throw new RetryablePortConflict(port, conflict);
    }
    const stderrText = state.getStderr().trim();
    throw new BackendStartupError(
      `Child backend exited immediately after spawn (${state.getExitInfo()}). ${state.getStderr().trim() ? `stderr: ${state.getStderr().trim()}` : ""}`,
    );
  }

  // Immediate check after spawn (no delay)
  if (state.getExited()) {
    await new Promise((resolve) => setTimeout(resolve, 100));
    const conflict = checkPortConflict();
    if (conflict) {
      throw new RetryablePortConflict(port, conflict);
    }
    const stderrText = state.getStderr().trim();
    throw new BackendStartupError(
      `Child backend exited immediately after spawn (${state.getExitInfo()}). ${state.getStderr().trim() ? `stderr: ${state.getStderr().trim()}` : ""}`,
    );
  }

  while (Date.now() - startTime < timeoutMs) {
    const spawnErr = state.getSpawnError();
    if (spawnErr) {
      throw new BackendStartupError(`Child backend failed to spawn: ${spawnErr.message}`, spawnErr);
    }

    // Check for port conflict FIRST
    const conflict = checkPortConflict();
    if (conflict) {
      throw new RetryablePortConflict(port, conflict);
    }

    // Check if process exited
    const exitedCheck = await checkForPortConflictAndExit();
    if (exitedCheck) return exitedCheck;

    if (typeof child.pid !== "number") {
      throw new BackendStartupError("Spawned backend child process has no PID.");
    }

    try {
      const response = await fetch(diagnosticsUrl, { cache: "no-store" });
      // Check for port conflict after fetch
      const postFetchConflict = checkPortConflict();
      if (postFetchConflict) {
        throw new RetryablePortConflict(port, postFetchConflict);
      }

      const exitedCheck2 = await checkForPortConflictAndExit();
      if (exitedCheck2) return exitedCheck2;

      if (response.status === 200) {
        const payload = (await response.json()) as unknown;
        if (
          typeof payload === "object" &&
          payload !== null &&
          typeof (payload as Partial<BackendDiagnostics>).pid === "number" &&
          (payload as Partial<BackendDiagnostics>).ppid === child.pid
        ) {
          state.onObservedServerPid((payload as BackendDiagnostics).pid);
        }

        const verified = validateDiagnosticsPayload(payload, {
          childPid: child.pid,
          testRunId: expected.testRunId,
          expectedDatabaseIdentity: expected.expectedDatabaseIdentity,
          expectedStorageIdentity: expected.expectedStorageIdentity,
        });

        await verifyTcpPortListening(port, "127.0.0.1", 2000);

        if (state.getExited() || !isProcessRunning(verified.pid)) {
          throw new BackendStartupError(
            `Child backend PID ${verified.pid} died immediately after diagnostics verification.`,
          );
        }

        return verified;
      }

      if (response.status === 404) {
        throw new BackendIdentityError(
          `Server on port ${port} returned HTTP 404 for test diagnostics (likely a non-test server or diagnostics disabled).`,
        );
      }
    } catch (err) {
      if (
        err instanceof BackendIdentityError ||
        err instanceof BackendStartupError ||
        err instanceof RetryablePortConflict
      ) {
        throw err;
      }
      // Also check stderr for port conflicts when fetch fails (e.g., connection refused)
      const catchConflict = checkPortConflict();
      if (catchConflict) {
        throw new RetryablePortConflict(port, catchConflict);
      }
      // Connection refused / not listening yet — continue polling unless process exited
    }

    // Check for port conflict one more time before sleeping
    const preSleepConflict = checkPortConflict();
    if (preSleepConflict) {
      throw new RetryablePortConflict(port, preSleepConflict);
    }

    // Check if process exited before sleeping
    const exitedCheck3 = await checkForPortConflictAndExit();
    if (exitedCheck3) return exitedCheck3;

    await new Promise((resolve) => setTimeout(resolve, pollIntervalMs));
  }

  const finalStderr = state.getStderr().trim();
  if (isPortBindingConflict(finalStderr)) {
    throw new RetryablePortConflict(port, finalStderr);
  }
  if (state.getExited()) {
    throw new BackendStartupError(
      `Child backend exited during startup (${state.getExitInfo()}). ${finalStderr ? `stderr: ${finalStderr}` : ""}`,
    );
  }
  throw new BackendStartupError(
    `Backend on port ${port} did not become ready with verified identity within ${timeoutMs}ms.${state.getStderr().trim() ? ` stderr: ${state.getStderr().trim()}` : ""}`,
  );
}

export async function startTestBackend(
  config: TestBackendConfig,
  options?: StartTestBackendOptions,
): Promise<TestBackendProcess> {
  const maxPortAttempts = options?.maxPortAttempts ?? 5;
  const startupTimeoutMs = options?.startupTimeoutMs ?? 30000;
  const pollIntervalMs = options?.pollIntervalMs ?? 250;

  if (maxPortAttempts < 1) {
    throw new RangeError("maxPortAttempts must be at least 1.");
  }

  if (!options?.skipDbInit) {
    await initializeTestDatabase(config);
  }

  const expectedDatabaseIdentity = computeCanonicalPathIdentity("sqlite", config.dbPath);
  const expectedStorageIdentity = computeCanonicalPathIdentity("dir", config.storageRoot);

  let lastPortError: RetryablePortConflict | null = null;

  for (let attempt = 1; attempt <= maxPortAttempts; attempt++) {
    const candidatePort = options?.portSelector
      ? await options.portSelector(attempt)
      : attempt === 1 && config.port > 0
        ? config.port
        : await allocateEphemeralPort("127.0.0.1");

    config.port = candidatePort;

    const env: NodeJS.ProcessEnv = {
      ...process.env,
      ENVIRONMENT: "test",
      CONTRACT_TEST_MODE: "1",
      CONTRACT_TEST_RUN_ID: config.testRunId,
      DATABASE_URL: config.databaseUrl,
      CONTRACT_STORAGE_PATH: config.storageRoot,
      PYTHONPATH: config.backendDir,
    };

    const child = options?.spawnBackendProcess
      ? options.spawnBackendProcess(candidatePort, config, env)
      : child_process.spawn(
          config.pythonExecutable,
          ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(candidatePort)],
          {
            cwd: config.backendDir,
            env,
            stdio: ["ignore", "pipe", "pipe"],
          },
        );

    let stderrBuffer = "";
    let stderrAtExit: string | null = null;
    let exited = false;
    let exitCode: number | null = null;
    let exitSignal: NodeJS.Signals | null = null;
    let spawnError: Error | null = null;

    const onStdout = (data: Buffer) => {
      const text = data.toString().trim();
      if (text) console.log(`[Test Backend stdout] ${text}`);
    };
    const onStderr = (data: Buffer) => {
      const chunk = data.toString();
      stderrBuffer += chunk;
      const trimmed = chunk.trim();
      if (trimmed) console.error(`[Test Backend stderr] ${trimmed}`);
    };
    const onError = (err: Error) => {
      spawnError = err;
    };
    const onExit = (code: number | null, signal: NodeJS.Signals | null) => {
      exited = true;
      exitCode = code;
      exitSignal = signal;
      // Capture stderr at the exact moment of process exit
      stderrAtExit = stderrBuffer;
    };

    child.stdout?.on("data", onStdout);
    child.stderr?.on("data", onStderr);
    child.on("error", onError);
    child.on("exit", onExit);

    const cleanupListeners = () => {
      child.stdout?.removeListener("data", onStdout);
      child.stderr?.removeListener("data", onStderr);
      child.removeListener("error", onError);
      child.removeListener("exit", onExit);
    };

    // Small delay to allow stderr to populate for fast-failing processes (e.g., port conflicts)
    await new Promise((resolve) => setTimeout(resolve, 100));

    let observedServerPid: number | null = null;
    try {
      const diagnostics = await waitForVerifiedBackendReady(
        child,
        candidatePort,
        {
          testRunId: config.testRunId,
          expectedDatabaseIdentity,
          expectedStorageIdentity,
        },
        {
          getExited: () => exited || child.exitCode !== null || child.signalCode !== null,
          getExitInfo: () => `code=${exitCode ?? child.exitCode}, signal=${exitSignal ?? child.signalCode}`,
          getStderr: () => stderrBuffer,
          getStderrAtExit: () => stderrAtExit,
          getSpawnError: () => spawnError,
          onObservedServerPid: (pid) => {
            observedServerPid = pid;
          },
        },
        startupTimeoutMs,
        pollIntervalMs,
      );

      return {
        process: child,
        pid: diagnostics.pid,
        launcherPid: child.pid!,
        config,
        dbPath: config.dbPath,
        storageRoot: config.storageRoot,
        expectedDatabaseIdentity,
        expectedStorageIdentity,
        diagnostics,
        cleanupListeners,
      };
    } catch (error) {
      await terminateChildProcess(child, {
        cleanupListeners,
        extraPids: observedServerPid ? [observedServerPid] : undefined,
      });

      if (error instanceof RetryablePortConflict) {
        lastPortError = error;
        console.warn(
          `[Test Backend] Port-binding conflict on port ${candidatePort} (attempt ${attempt}/${maxPortAttempts}). Retrying...`,
        );
        continue;
      }

      throw error;
    }
  }

  throw new PortBindingConflictError(
    `Exhausted ${maxPortAttempts} port-binding attempts without starting verified test backend. Last conflict: ${lastPortError?.details ?? "unknown"}`,
    maxPortAttempts,
  );
}

export function configureFrontendProxyEnv(backendPort: number): {
  backendApiUrl: string;
  restore: () => void;
} {
  const prevBackendApiUrl = process.env.BACKEND_API_URL;
  const backendApiUrl = `http://127.0.0.1:${backendPort}`;
  process.env.BACKEND_API_URL = backendApiUrl;
  let restored = false;

  return {
    backendApiUrl,
    restore: () => {
      if (restored) return;
      restored = true;
      if (prevBackendApiUrl === undefined) {
        delete process.env.BACKEND_API_URL;
      } else {
        process.env.BACKEND_API_URL = prevBackendApiUrl;
      }
    },
  };
}

export async function startTestFrontend(
  options: StartTestFrontendOptions,
): Promise<TestFrontendProcess> {
  const frontendDir = options.frontendDir ?? path.resolve(__dirname, "..");
  const maxPortAttempts = options.maxPortAttempts ?? 5;
  const startupTimeoutMs = options.startupTimeoutMs ?? 60000;
  const nextBin = require.resolve("next/dist/bin/next", { paths: [frontendDir] });
  const distDirName = `.next-e2e-${options.testRunId}`;
  const distDirPath = path.join(frontendDir, distDirName);

  const proxyEnv = configureFrontendProxyEnv(options.backendPort);
  const prevNextDistDir = process.env.NEXT_DIST_DIR;
  process.env.NEXT_DIST_DIR = distDirName;

  const trackedConfigFiles = [
    path.join(frontendDir, "tsconfig.json"),
    path.join(frontendDir, "next-env.d.ts"),
  ].map((filePath) => ({
    filePath,
    existed: fs.existsSync(filePath),
    originalContent: fs.existsSync(filePath) ? fs.readFileSync(filePath) : null,
  }));

  let envRestored = false;
  const restoreEnv = () => {
    if (envRestored) return;
    envRestored = true;
    proxyEnv.restore();
    if (prevNextDistDir === undefined) {
      delete process.env.NEXT_DIST_DIR;
    } else {
      process.env.NEXT_DIST_DIR = prevNextDistDir;
    }
    for (const snapshot of trackedConfigFiles) {
      try {
        if (snapshot.existed && snapshot.originalContent !== null) {
          const current = fs.existsSync(snapshot.filePath)
            ? fs.readFileSync(snapshot.filePath)
            : null;
          if (!current || !current.equals(snapshot.originalContent)) {
            fs.writeFileSync(snapshot.filePath, snapshot.originalContent);
          }
        }
      } catch {
        // Best-effort restore; if needed, errors surface during build/lint checks
      }
    }
  };

  for (let attempt = 1; attempt <= maxPortAttempts; attempt++) {
    const port = await allocateEphemeralPort("127.0.0.1");
    const env: NodeJS.ProcessEnv = {
      ...process.env,
      BACKEND_API_URL: proxyEnv.backendApiUrl,
      NEXT_DIST_DIR: distDirName,
    };

    const child = child_process.spawn(
      process.execPath,
      [nextBin, "dev", "--hostname", "127.0.0.1", "--port", String(port)],
      {
        cwd: frontendDir,
        env,
        stdio: ["ignore", "pipe", "pipe"],
      },
    );

    let stderrBuffer = "";
    let exited = false;
    let spawnError: Error | null = null;

    const onStdout = (data: Buffer) => {
      const text = data.toString().trim();
      if (text) console.log(`[Test Frontend stdout] ${text}`);
    };
    const onStderr = (data: Buffer) => {
      const chunk = data.toString();
      stderrBuffer += chunk;
      const trimmed = chunk.trim();
      if (trimmed) console.error(`[Test Frontend stderr] ${trimmed}`);
    };
    const onError = (err: Error) => {
      spawnError = err;
    };
    const onExit = () => {
      exited = true;
    };

    child.stdout?.on("data", onStdout);
    child.stderr?.on("data", onStderr);
    child.on("error", onError);
    child.on("exit", onExit);

    const cleanupListeners = () => {
      child.stdout?.removeListener("data", onStdout);
      child.stderr?.removeListener("data", onStderr);
      child.removeListener("error", onError);
      child.removeListener("exit", onExit);
    };

    try {
      const startTime = Date.now();
      const baseUrl = `http://127.0.0.1:${port}`;
      let verified = false;

      while (Date.now() - startTime < startupTimeoutMs) {
        if (spawnError) {
          throw new BackendStartupError(`Failed to spawn test frontend: ${spawnError.message}`, spawnError);
        }
        if (exited || child.exitCode !== null || child.signalCode !== null) {
          if (isPortBindingConflict(stderrBuffer)) {
            throw new RetryablePortConflict(port, stderrBuffer);
          }
          throw new BackendStartupError(
            `Test frontend exited prematurely (code=${child.exitCode}). ${stderrBuffer}`,
          );
        }

        try {
          const diagResponse = await fetch(`${baseUrl}/api/__test/diagnostics`, {
            cache: "no-store",
          });
          if (diagResponse.status === 200) {
            const payload = (await diagResponse.json()) as Partial<BackendDiagnostics>;
            if (payload.test_run_id !== options.testRunId) {
              throw new BackendIdentityError(
                `Frontend proxy routed to wrong backend test_run_id: expected '${options.testRunId}', got '${String(payload.test_run_id)}'`,
              );
            }
            if (
              options.expectedBackendPid !== undefined &&
              payload.pid !== options.expectedBackendPid
            ) {
              throw new BackendIdentityError(
                `Frontend proxy routed to wrong backend PID: expected ${options.expectedBackendPid}, got ${String(payload.pid)}`,
              );
            }
            if (
              options.expectedDatabaseIdentity !== undefined &&
              payload.database_identity !== options.expectedDatabaseIdentity
            ) {
              throw new BackendIdentityError(
                `Frontend proxy routed to wrong database identity: expected '${options.expectedDatabaseIdentity}', got '${String(payload.database_identity)}'`,
              );
            }
            if (
              options.expectedStorageIdentity !== undefined &&
              payload.storage_identity !== options.expectedStorageIdentity
            ) {
              throw new BackendIdentityError(
                `Frontend proxy routed to wrong storage identity: expected '${options.expectedStorageIdentity}', got '${String(payload.storage_identity)}'`,
              );
            }
            verified = true;
            break;
          }
        } catch (err) {
          if (err instanceof BackendIdentityError || err instanceof BackendStartupError) {
            throw err;
          }
        }

        await new Promise((resolve) => setTimeout(resolve, 300));
      }

      if (!verified) {
        throw new BackendStartupError(
          `Test frontend on port ${port} did not become ready with verified API proxy within ${startupTimeoutMs}ms.`,
        );
      }

      return {
        process: child,
        pid: child.pid!,
        port,
        baseUrl,
        backendPort: options.backendPort,
        distDirPath,
        restoreEnv,
        cleanupListeners,
      };
    } catch (error) {
      await terminateChildProcess(child, { cleanupListeners });
      if (error instanceof RetryablePortConflict && attempt < maxPortAttempts) {
        continue;
      }
      restoreEnv();
      try {
        if (fs.existsSync(distDirPath)) {
          fs.rmSync(distDirPath, { recursive: true, force: true });
        }
      } catch {
        // best-effort cleanup of temp distDir on startup failure
      }
      if (error instanceof RetryablePortConflict) {
        throw new PortBindingConflictError(
          `Exhausted ${maxPortAttempts} frontend port attempts.`,
          maxPortAttempts,
        );
      }
      throw error;
    }
  }

  restoreEnv();
  throw new PortBindingConflictError(
    `Exhausted ${maxPortAttempts} frontend port attempts.`,
    maxPortAttempts,
  );
}

export async function stopTestFrontend(frontend: TestFrontendProcess): Promise<void> {
  let shutdownErr: unknown = null;
  try {
    await terminateChildProcess(frontend.process, {
      cleanupListeners: frontend.cleanupListeners,
    });
  } catch (err) {
    shutdownErr = err;
  } finally {
    frontend.restoreEnv();
    try {
      if (fs.existsSync(frontend.distDirPath)) {
        fs.rmSync(frontend.distDirPath, { recursive: true, force: true });
      }
    } catch (err) {
      if (!shutdownErr) {
        shutdownErr = err;
      }
    }
  }
  if (shutdownErr) {
    throw shutdownErr;
  }
}

export async function stopTestBackendProcess(backend: TestBackendProcess): Promise<void> {
  await terminateChildProcess(backend.process, {
    cleanupListeners: backend.cleanupListeners,
    extraPids: backend.pid !== backend.launcherPid ? [backend.pid] : undefined,
  });
}

export function removeTemporaryDatabaseFiles(dbPath: string): void {
  const candidates = [dbPath, `${dbPath}-wal`, `${dbPath}-shm`, `${dbPath}-journal`];
  const maxRetries = process.platform === "win32" ? 10 : 1;
  const retryDelayMs = 200;

  for (const candidate of candidates) {
    if (!fs.existsSync(candidate)) {
      continue;
    }
    let lastError: Error | null = null;
    for (let attempt = 1; attempt <= maxRetries; attempt++) {
      try {
        fs.unlinkSync(candidate);
        lastError = null;
        break;
      } catch (err) {
        lastError = err instanceof Error ? err : new Error(String(err));
        const isBusy =
          lastError.message.includes("EBUSY") ||
          lastError.message.includes("EPERM") ||
          lastError.message.includes("EACCES") ||
          (lastError as NodeJS.ErrnoException).code === "EBUSY" ||
          (lastError as NodeJS.ErrnoException).code === "EPERM" ||
          (lastError as NodeJS.ErrnoException).code === "EACCES";
        if (isBusy && attempt < maxRetries) {
          // Wait for Windows file handle to be released
          const delay = retryDelayMs * attempt;
          const start = Date.now();
          while (Date.now() - start < delay) {
            // busy-wait to avoid setTimeout overhead in sync context
          }
          continue;
        }
        // Non-retryable error or retries exhausted
        break;
      }
    }
    if (lastError) {
      const message = lastError.message;
      throw new DatabaseCleanupError(
        `Failed to delete temporary database file at ${candidate} after ${maxRetries} attempt(s): ${message}`,
        lastError,
      );
    }
    // Verify deletion
    if (fs.existsSync(candidate)) {
      throw new DatabaseCleanupError(
        `Temporary database file still exists after deletion: ${candidate}`,
      );
    }
  }
}

export async function stopTestBackend(
  backend: TestBackendProcess,
  options?: { removeDb?: boolean; removeEmptyStorageAndTempRoot?: boolean },
): Promise<void> {
  await stopTestBackendProcess(backend);

  if (options?.removeDb !== false) {
    removeTemporaryDatabaseFiles(backend.dbPath);
  }
  if (options?.removeEmptyStorageAndTempRoot !== false) {
    if (fs.existsSync(backend.storageRoot)) {
      const remaining = fs.readdirSync(backend.storageRoot, { recursive: true });
      if (remaining.length > 0) {
        throw new StorageCleanupError(
          `Storage directory is not empty during backend stop (${remaining.length} entries remain).`,
          backend.storageRoot,
        );
      }
      fs.rmdirSync(backend.storageRoot);
      if (fs.existsSync(backend.storageRoot)) {
        throw new StorageCleanupError(
          `Storage root still exists after removal: ${backend.storageRoot}`,
          backend.storageRoot,
        );
      }
    }
    if (
      fs.existsSync(backend.tempRoot) &&
      fs.readdirSync(backend.tempRoot).length === 0
    ) {
      fs.rmdirSync(backend.tempRoot);
    }
  }
}

function normalizePathForComparison(targetPath: string): string {
  const resolved = path.resolve(targetPath);
  return process.platform === "win32" ? resolved.toLowerCase() : resolved;
}

function isStrictlyInsideRoot(candidatePath: string, rootPath: string): boolean {
  const normCandidate = normalizePathForComparison(candidatePath);
  const normRoot = normalizePathForComparison(rootPath);
  const rootWithSep = normRoot.endsWith(path.sep) ? normRoot : normRoot + path.sep;
  return normCandidate !== normRoot && normCandidate.startsWith(rootWithSep);
}

function pathExistsLstat(targetPath: string): boolean {
  try {
    fs.lstatSync(targetPath);
    return true;
  } catch (err) {
    if ((err as NodeJS.ErrnoException).code === "ENOENT") {
      return false;
    }
    throw err;
  }
}

function resolveContainedStoragePath(storageRoot: string, storageKey: string): string {
  if (!storageKey || typeof storageKey !== "string" || !storageKey.trim()) {
    throw new PathTraversalError(`Invalid empty storage key.`, storageRoot);
  }
  if (storageKey.includes("\0")) {
    throw new PathTraversalError(`Invalid NUL byte in storage key.`, storageRoot);
  }
  if (
    path.isAbsolute(storageKey) ||
    storageKey.startsWith("/") ||
    storageKey.startsWith("\\") ||
    /^[A-Za-z]:/.test(storageKey)
  ) {
    throw new PathTraversalError(
      `Path traversal detected: absolute storage key '${storageKey}' is rejected.`,
      storageKey,
    );
  }

  const segments = storageKey.split(/[\\/]+/);
  if (segments.some((seg) => seg === "..")) {
    throw new PathTraversalError(
      `Path traversal detected: '${storageKey}' contains '..' segments.`,
      storageKey,
    );
  }

  const resolvedRoot = fs.existsSync(storageRoot)
    ? fs.realpathSync.native(storageRoot)
    : path.resolve(storageRoot);

  // Walk through each path component from the storage root to the target,
  // checking each component for symlinks/junctions that could escape the storage root.
  let currentPath = resolvedRoot;
  for (const segment of segments) {
    currentPath = path.join(currentPath, segment);

    // Check if this component exists and is a symlink/junction
    if (pathExistsLstat(currentPath)) {
      const stat = fs.lstatSync(currentPath);
      if (stat.isSymbolicLink()) {
        const realTarget = fs.realpathSync.native(currentPath);
        if (!isStrictlyInsideRoot(realTarget, resolvedRoot)) {
          throw new PathTraversalError(
            `Symlink traversal detected: path component '${segment}' in '${storageKey}' points outside test storage root.`,
            currentPath,
          );
        }
      }
    }
  }

  const candidatePath = path.resolve(resolvedRoot, storageKey);

  if (!isStrictlyInsideRoot(candidatePath, resolvedRoot)) {
    throw new PathTraversalError(
      `Path traversal detected: '${storageKey}' resolves outside test storage root '${resolvedRoot}'.`,
      candidatePath,
    );
  }

  // Also check realpath for symlink/junction escapes when target or parent exists
  if (pathExistsLstat(candidatePath)) {
    const stat = fs.lstatSync(candidatePath);
    if (stat.isSymbolicLink()) {
      const realTarget = fs.realpathSync.native(candidatePath);
      if (!isStrictlyInsideRoot(realTarget, resolvedRoot)) {
        throw new PathTraversalError(
          `Symlink traversal detected: '${storageKey}' points outside test storage root.`,
          candidatePath,
        );
      }
    }
  }

  return candidatePath;
}

function removeEmptySubdirectories(dirPath: string, isRoot: boolean): void {
  if (!fs.existsSync(dirPath)) {
    return;
  }
  const entries = fs.readdirSync(dirPath, { withFileTypes: true });
  for (const entry of entries) {
    if (entry.isDirectory()) {
      const childDir = path.join(dirPath, entry.name);
      removeEmptySubdirectories(childDir, false);
    }
  }
  if (!isRoot) {
    const remaining = fs.readdirSync(dirPath);
    if (remaining.length === 0) {
      fs.rmdirSync(dirPath);
    }
  }
}

export function cleanupTestStorage(options: {
  storageRoot: string;
  trackedKeys: string[];
  removeStorageRoot?: boolean;
  unlinkFile?: (filePath: string) => void;
}): StorageCleanupResult {
  const { storageRoot, trackedKeys } = options;
  const removeStorageRoot = options.removeStorageRoot ?? true;
  const unlinkFn = options.unlinkFile ?? ((p: string) => fs.unlinkSync(p));

  if (!storageRoot || !path.isAbsolute(storageRoot)) {
    throw new StorageCleanupError(
      `Refusing storage cleanup: invalid or non-absolute storageRoot '${storageRoot}'.`,
      storageRoot,
    );
  }

  // Step 1: Resolve and validate ALL tracked keys first (never touch outside paths).
  const resolvedPaths = trackedKeys.map((key) => ({
    key,
    resolvedPath: resolveContainedStoragePath(storageRoot, key),
  }));

  let deletedCount = 0;
  let missingCount = 0;

  // Step 2: Delete each tracked file and immediately verify absence.
  for (const { resolvedPath } of resolvedPaths) {
    if (pathExistsLstat(resolvedPath)) {
      try {
        unlinkFn(resolvedPath);
      } catch (err) {
        const message = err instanceof Error ? err.message : String(err);
        throw new StorageCleanupError(
          `Storage deletion failed at '${resolvedPath}': ${message}`,
          resolvedPath,
          err,
        );
      }
      if (pathExistsLstat(resolvedPath)) {
        throw new StorageCleanupError(
          `Storage cleanup verification failed: tracked file still exists at '${resolvedPath}'.`,
          resolvedPath,
        );
      }
      deletedCount += 1;
    } else {
      missingCount += 1;
    }
  }

  // Step 3: Remove empty nested directories created inside storageRoot (never delete non-empty dirs).
  if (fs.existsSync(storageRoot)) {
    removeEmptySubdirectories(storageRoot, true);

    // Step 4: Verify no unexpected files or directories remain inside storageRoot.
    const remainingEntries = fs.readdirSync(storageRoot, { recursive: true }) as Array<string | Buffer>;
    if (remainingEntries.length > 0) {
      const formatted = remainingEntries.map((entry) => String(entry)).join(", ");
      throw new StorageCleanupError(
        `Storage cleanup verification failed: ${remainingEntries.length} unexpected entries remain in '${storageRoot}': ${formatted}`,
        storageRoot,
      );
    }

    // Step 5: Remove temporary storage directory only after contents are verified absent.
    let storageRootRemoved = false;
    if (removeStorageRoot) {
      try {
        fs.rmdirSync(storageRoot);
      } catch (err) {
        const message = err instanceof Error ? err.message : String(err);
        throw new StorageCleanupError(
          `Failed to remove empty storage directory '${storageRoot}': ${message}`,
          storageRoot,
          err,
        );
      }
      if (fs.existsSync(storageRoot)) {
        throw new StorageCleanupError(
          `Storage root directory still exists after removal: '${storageRoot}'.`,
          storageRoot,
        );
      }
      storageRootRemoved = true;
    }

    console.log(
      `[Storage Cleanup] Verified clean: deleted=${deletedCount}, missing=${missingCount}, remaining=0`,
    );
    return {
      deletedCount,
      missingCount,
      remainingCount: 0,
      storageRootRemoved,
    };
  }

  console.log(
    `[Storage Cleanup] Verified clean (storage root already absent): deleted=${deletedCount}, missing=${missingCount}, remaining=0`,
  );
  return {
    deletedCount,
    missingCount,
    remainingCount: 0,
    storageRootRemoved: true,
  };
}

const EXPECTED_TABLES = [
  "contract_risk_review_events",
  "contract_risk_finding_evidence",
  "contract_risk_findings",
  "contract_version_risk_assessments",
  "contract_clause_review_events",
  "contract_clause_source_spans",
  "contract_clauses",
  "contract_version_clause_analyses",
  "contract_structure_elements",
  "contract_version_structures",
  "contract_normalized_block_structure_elements",
  "contract_normalized_blocks",
  "contract_version_normalizations",
  "contract_version_quality_assessments",
  "contract_quality_warnings",
  "contract_version_extractions",
  "contract_extraction_blocks",
  "contract_versions",
  "contract_tags",
  "contracts",
];

const FORBIDDEN_DEV_DB_NAMES = new Set([
  "contract_intelligence.db",
  "app.db",
  "dev.db",
  "development.db",
  "prod.db",
  "production.db",
]);

export async function cleanupTestDatabase(options: {
  dbPath: string;
  expectedDbPath?: string;
  resources: TrackedDatabaseResources;
  beforeVerifyHook?: (db: {
    run: (sql: string, params?: unknown[]) => Promise<number>;
  }) => Promise<void>;
}): Promise<DatabaseCleanupResult> {
  const { dbPath, expectedDbPath, resources } = options;

  if (!dbPath || !path.isAbsolute(dbPath)) {
    throw new DatabaseCleanupError(
      `Refusing database cleanup: invalid or non-absolute database path '${dbPath}'.`,
    );
  }
  if (FORBIDDEN_DEV_DB_NAMES.has(path.basename(dbPath).toLowerCase())) {
    throw new DatabaseCleanupError(
      `Refusing database cleanup: '${dbPath}' matches a protected database filename.`,
    );
  }
  if (expectedDbPath !== undefined) {
    if (normalizePathForComparison(dbPath) !== normalizePathForComparison(expectedDbPath)) {
      throw new DatabaseCleanupError(
        `Refusing database cleanup: target '${dbPath}' does not match expected test database '${expectedDbPath}'.`,
      );
    }
  }
  if (!fs.existsSync(dbPath)) {
    throw new DatabaseCleanupError(
      `Database file not found at '${dbPath}'. Refusing to create empty database.`,
    );
  }

  const sqlite3 = await import("sqlite3").then((m) => m.default);
  const db = new sqlite3.Database(dbPath);

  const runSql = (sql: string, params: unknown[] = []): Promise<number> =>
    new Promise<number>((resolve, reject) => {
      db.run(sql, params, function (err) {
        if (err) {
          reject(new DatabaseCleanupError(`SQL statement failed (${sql}): ${err.message}`, err));
        } else {
          resolve(this.changes ?? 0);
        }
      });
    });

  const allSql = <T extends Record<string, unknown>>(
    sql: string,
    params: unknown[] = [],
  ): Promise<T[]> =>
    new Promise<T[]>((resolve, reject) => {
      db.all(sql, params, (err, rows) => {
        if (err) {
          reject(new DatabaseCleanupError(`SQL query failed (${sql}): ${err.message}`, err));
        } else {
          resolve((rows ?? []) as T[]);
        }
      });
    });

  let primaryError: unknown = null;
  let totalDeletedRows = 0;
  const verifiedTables: string[] = [];

  try {
    await runSql("PRAGMA foreign_keys = ON");

    const tablesRows = await allSql<{ name: string }>(
      "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name",
    );
    const tables = tablesRows.map((r) => r.name);
    for (const expected of EXPECTED_TABLES) {
      if (!tables.includes(expected)) {
        throw new DatabaseCleanupError(
          `Expected table '${expected}' not found in test database '${dbPath}'.`,
        );
      }
    }

    const steps: Array<{ sql: string; params: number[] }> = [];
    const ph = (ids: number[]) => ids.map(() => "?").join(",");

    if (resources.riskReviewEventIds.length > 0) {
      steps.push({
        sql: `DELETE FROM contract_risk_review_events WHERE id IN (${ph(resources.riskReviewEventIds)})`,
        params: resources.riskReviewEventIds,
      });
    }
    if (resources.clauseReviewEventIds.length > 0) {
      steps.push({
        sql: `DELETE FROM contract_clause_review_events WHERE id IN (${ph(resources.clauseReviewEventIds)})`,
        params: resources.clauseReviewEventIds,
      });
    }
    if (resources.warningIds.length > 0) {
      steps.push({
        sql: `DELETE FROM contract_quality_warnings WHERE id IN (${ph(resources.warningIds)})`,
        params: resources.warningIds,
      });
    }
    if (resources.findingIds.length > 0) {
      steps.push({
        sql: `DELETE FROM contract_risk_review_events WHERE finding_id IN (${ph(resources.findingIds)})`,
        params: resources.findingIds,
      });
      steps.push({
        sql: `DELETE FROM contract_risk_finding_evidence WHERE finding_id IN (${ph(resources.findingIds)})`,
        params: resources.findingIds,
      });
      steps.push({
        sql: `DELETE FROM contract_risk_findings WHERE id IN (${ph(resources.findingIds)})`,
        params: resources.findingIds,
      });
    }
    if (resources.assessmentIds.length > 0) {
      steps.push({
        sql: `DELETE FROM contract_version_risk_assessments WHERE id IN (${ph(resources.assessmentIds)})`,
        params: resources.assessmentIds,
      });
    }
    if (resources.clauseIds.length > 0) {
      steps.push({
        sql: `DELETE FROM contract_clause_review_events WHERE clause_id IN (${ph(resources.clauseIds)})`,
        params: resources.clauseIds,
      });
      steps.push({
        sql: `DELETE FROM contract_clause_source_spans WHERE clause_id IN (${ph(resources.clauseIds)})`,
        params: resources.clauseIds,
      });
      steps.push({
        sql: `UPDATE contract_clauses SET parent_clause_id = NULL WHERE id IN (${ph(resources.clauseIds)})`,
        params: resources.clauseIds,
      });
      steps.push({
        sql: `DELETE FROM contract_clauses WHERE id IN (${ph(resources.clauseIds)})`,
        params: resources.clauseIds,
      });
    }
    if (resources.analysisIds.length > 0) {
      steps.push({
        sql: `DELETE FROM contract_version_clause_analyses WHERE id IN (${ph(resources.analysisIds)})`,
        params: resources.analysisIds,
      });
    }
    if (resources.normalizationIds.length > 0) {
      steps.push({
        sql: `DELETE FROM contract_normalized_block_structure_elements WHERE normalized_block_id IN (SELECT id FROM contract_normalized_blocks WHERE normalization_id IN (${ph(resources.normalizationIds)}))`,
        params: resources.normalizationIds,
      });
      steps.push({
        sql: `DELETE FROM contract_normalized_blocks WHERE normalization_id IN (${ph(resources.normalizationIds)})`,
        params: resources.normalizationIds,
      });
      steps.push({
        sql: `DELETE FROM contract_version_normalizations WHERE id IN (${ph(resources.normalizationIds)})`,
        params: resources.normalizationIds,
      });
    }
    if (resources.qualityAssessmentIds.length > 0) {
      steps.push({
        sql: `DELETE FROM contract_quality_warnings WHERE assessment_id IN (${ph(resources.qualityAssessmentIds)})`,
        params: resources.qualityAssessmentIds,
      });
      steps.push({
        sql: `DELETE FROM contract_version_quality_assessments WHERE id IN (${ph(resources.qualityAssessmentIds)})`,
        params: resources.qualityAssessmentIds,
      });
    }
    if (resources.structureIds.length > 0) {
      steps.push({
        sql: `DELETE FROM contract_structure_elements WHERE structure_id IN (${ph(resources.structureIds)})`,
        params: resources.structureIds,
      });
      steps.push({
        sql: `DELETE FROM contract_version_structures WHERE id IN (${ph(resources.structureIds)})`,
        params: resources.structureIds,
      });
    }
    if (resources.versionIds.length > 0) {
      steps.push({
        sql: `UPDATE contract_versions SET current_extraction_id = NULL WHERE id IN (${ph(resources.versionIds)})`,
        params: resources.versionIds,
      });
    }
    if (resources.extractionIds.length > 0) {
      steps.push({
        sql: `DELETE FROM contract_extraction_blocks WHERE extraction_id IN (${ph(resources.extractionIds)})`,
        params: resources.extractionIds,
      });
      steps.push({
        sql: `DELETE FROM contract_version_extractions WHERE id IN (${ph(resources.extractionIds)})`,
        params: resources.extractionIds,
      });
    }
    if (resources.versionIds.length > 0) {
      steps.push({
        sql: `DELETE FROM contract_versions WHERE id IN (${ph(resources.versionIds)})`,
        params: resources.versionIds,
      });
    }
    if (resources.contractIds.length > 0) {
      steps.push({
        sql: `DELETE FROM contract_tags WHERE contract_id IN (${ph(resources.contractIds)})`,
        params: resources.contractIds,
      });
      steps.push({
        sql: `DELETE FROM contracts WHERE id IN (${ph(resources.contractIds)})`,
        params: resources.contractIds,
      });
    }

    for (const step of steps) {
      const changed = await runSql(step.sql, step.params);
      totalDeletedRows += changed;
    }

    if (options.beforeVerifyHook) {
      await options.beforeVerifyHook({ run: runSql });
    }

    const verifications: Array<{ table: string; column: string; ids: number[] }> = [];
    if (resources.contractIds.length > 0) verifications.push({ table: "contracts", column: "id", ids: resources.contractIds });
    if (resources.versionIds.length > 0) verifications.push({ table: "contract_versions", column: "id", ids: resources.versionIds });
    if (resources.assessmentIds.length > 0) verifications.push({ table: "contract_version_risk_assessments", column: "id", ids: resources.assessmentIds });
    if (resources.findingIds.length > 0) {
      verifications.push({ table: "contract_risk_findings", column: "id", ids: resources.findingIds });
      verifications.push({ table: "contract_risk_finding_evidence", column: "finding_id", ids: resources.findingIds });
    }
    if (resources.extractionIds.length > 0) verifications.push({ table: "contract_version_extractions", column: "id", ids: resources.extractionIds });
    if (resources.analysisIds.length > 0) verifications.push({ table: "contract_version_clause_analyses", column: "id", ids: resources.analysisIds });
    if (resources.structureIds.length > 0) verifications.push({ table: "contract_version_structures", column: "id", ids: resources.structureIds });
    if (resources.normalizationIds.length > 0) verifications.push({ table: "contract_version_normalizations", column: "id", ids: resources.normalizationIds });
    if (resources.clauseIds.length > 0) verifications.push({ table: "contract_clauses", column: "id", ids: resources.clauseIds });
    if (resources.qualityAssessmentIds.length > 0) verifications.push({ table: "contract_version_quality_assessments", column: "id", ids: resources.qualityAssessmentIds });
    if (resources.warningIds.length > 0) verifications.push({ table: "contract_quality_warnings", column: "id", ids: resources.warningIds });
    if (resources.riskReviewEventIds.length > 0) verifications.push({ table: "contract_risk_review_events", column: "id", ids: resources.riskReviewEventIds });
    if (resources.clauseReviewEventIds.length > 0) verifications.push({ table: "contract_clause_review_events", column: "id", ids: resources.clauseReviewEventIds });

    for (const v of verifications) {
      const remainingRows = await allSql<Record<string, number>>(
        `SELECT ${v.column} AS val FROM ${v.table} WHERE ${v.column} IN (${ph(v.ids)})`,
        v.ids,
      );
      if (remainingRows.length > 0) {
        const remainingIds = remainingRows.map((r) => r.val).join(", ");
        throw new DatabaseCleanupError(
          `Database cleanup verification failed: ${remainingRows.length} records still exist in ${v.table} (${v.column} in [${remainingIds}]).`,
        );
      }
      verifiedTables.push(v.table);
    }

    console.log(
      `[Database Cleanup] Verified clean: deletedRows=${totalDeletedRows}, verifiedTables=${verifiedTables.length}`,
    );
    return {
      deletedRows: totalDeletedRows,
      verifiedTables,
    };
  } catch (err) {
    primaryError = err;
    throw err;
  } finally {
    await new Promise<void>((resolve, reject) => {
      db.close((closeErr) => {
        if (closeErr) {
          if (primaryError) {
            resolve();
          } else {
            reject(new DatabaseCleanupError(`Database close failed: ${closeErr.message}`, closeErr));
          }
        } else {
          resolve();
        }
      });
    });
  }
}

function toError(err: unknown): Error {
  return err instanceof Error ? err : new Error(String(err));
}

export async function runTeardownWithCleanup(options: {
  initialError?: unknown;
  cleanupDatabase?: () => Promise<unknown>;
  cleanupStorage?: () => Promise<unknown> | unknown;
  frontend?: TestFrontendProcess | null;
  backend?: TestBackendProcess | null;
  removeBackendTempFiles?: boolean;
}): Promise<void> {
  let primaryError: unknown = options.initialError ?? null;
  const secondaryErrors: Error[] = [];

  try {
    try {
      if (options.cleanupDatabase) {
        await options.cleanupDatabase();
      }
    } catch (err) {
      if (!primaryError) primaryError = err;
      else secondaryErrors.push(toError(err));
    }

    try {
      if (options.cleanupStorage) {
        await options.cleanupStorage();
      }
    } catch (err) {
      if (!primaryError) primaryError = err;
      else secondaryErrors.push(toError(err));
    }
  } finally {
    if (options.frontend) {
      try {
        await stopTestFrontend(options.frontend);
      } catch (err) {
        if (!primaryError) primaryError = err;
        else secondaryErrors.push(toError(err));
      }
    }

    if (options.backend) {
      try {
        await stopTestBackendProcess(options.backend);
      } catch (err) {
        if (!primaryError) primaryError = err;
        else secondaryErrors.push(toError(err));
      }

      if (options.removeBackendTempFiles !== false) {
        try {
          removeTemporaryDatabaseFiles(options.backend.dbPath);
          if (
            fs.existsSync(options.backend.tempRoot) &&
            fs.readdirSync(options.backend.tempRoot).length === 0
          ) {
            fs.rmdirSync(options.backend.tempRoot);
          }
        } catch (err) {
          if (!primaryError) primaryError = err;
          else secondaryErrors.push(toError(err));
        }
      }
    }
  }

  if (primaryError) {
    if (secondaryErrors.length > 0 && primaryError instanceof Error) {
      const details = secondaryErrors.map((e) => e.message).join("; ");
      primaryError.message = `${primaryError.message} [Secondary teardown errors: ${details}]`;
    }
    throw primaryError;
  }
}
