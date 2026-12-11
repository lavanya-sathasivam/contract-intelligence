import { expect, test } from "@playwright/test";
import * as child_process from "child_process";
import * as fs from "fs";
import * as http from "http";
import * as net from "net";
import * as os from "os";
import * as path from "path";
import { spawnSync } from "child_process";
import {
  allocateEphemeralPort,
  BackendIdentityError,
  BackendStartupError,
  cleanupTestDatabase,
  cleanupTestStorage,
  computeCanonicalPathIdentity,
  configureFrontendProxyEnv,
  createEmptyTrackedResources,
  createTestBackendConfig,
  DatabaseCleanupError,
  initializeTestDatabase,
  isProcessRunning,
  PathTraversalError,
  PortBindingConflictError,
  runTeardownWithCleanup,
  startTestBackend,
  StorageCleanupError,
  terminateChildProcess,
  type TestBackendConfig,
} from "./test-backend-runner";

function createTempDir(prefix: string): string {
  return fs.mkdtempSync(path.join(os.tmpdir(), prefix));
}

function safeRemoveDir(dirPath: string): void {
  if (fs.existsSync(dirPath)) {
    fs.rmSync(dirPath, { recursive: true, force: true });
  }
}

async function startFakeDiagnosticsServer(
  handler: (req: http.IncomingMessage, res: http.ServerResponse) => void,
): Promise<{ server: http.Server; port: number; close: () => Promise<void> }> {
  const server = http.createServer(handler);
  const port = await new Promise<number>((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address();
      if (!addr || typeof addr === "string") {
        reject(new Error("Invalid server address"));
        return;
      }
      resolve(addr.port);
    });
  });

  return {
    server,
    port,
    close: () =>
      new Promise<void>((resolve) => {
        server.close(() => resolve());
      }),
  };
}

function spawnIdleNodeProcess(): child_process.ChildProcess {
  return child_process.spawn(process.execPath, ["-e", "setInterval(() => {}, 1000);"], {
    stdio: ["ignore", "pipe", "pipe"],
  });
}

function spawnControlledBackendProcess(
  port: number,
  config: TestBackendConfig,
  env: NodeJS.ProcessEnv,
): child_process.ChildProcess {
  // Write script to temp file to avoid node -e argument parsing issues
  const script = `
const http = require("http");
const port = Number(process.argv[2]);
const dbId = process.argv[3];
const storageId = process.argv[4];
const server = http.createServer((req, res) => {
  if (req.url === "/api/__test/diagnostics") {
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(JSON.stringify({
      test_run_id: process.env.CONTRACT_TEST_RUN_ID,
      pid: process.pid,
      database_dialect: "sqlite",
      database_identity: dbId,
      storage_identity: storageId,
      alembic_revision: "0012_risk_intelligence"
    }));
    return;
  }
  res.writeHead(404);
  res.end("Not found");
});
server.on("error", (err) => {
  console.error("ERROR: [Errno 10048] error while attempting to bind on address ('127.0.0.1', " + port + "): " + err.code);
  setTimeout(() => process.exit(1), 10);
});
server.listen(port, "127.0.0.1");
process.on("SIGTERM", () => server.close(() => process.exit(0)));
`;
  const expectedDbId = computeCanonicalPathIdentity("sqlite", config.dbPath);
  const expectedStorageId = computeCanonicalPathIdentity("dir", config.storageRoot);
  const scriptPath = path.join(config.tempRoot, `controlled_backend_${port}.js`);
  fs.writeFileSync(scriptPath, script, "utf8");
  return child_process.spawn(
    process.execPath,
    [scriptPath, String(port), expectedDbId, expectedStorageId],
    { env, stdio: ["ignore", "pipe", "pipe"] },
  );
}

test.describe("Test Backend Runner & Strict Cleanup Failure-Path Suite", () => {
  test("1. Correct real backend process responds with verified identity and cleans up", async () => {
    const tempDir = createTempDir("ci-runner-pass-");
    const config = createTestBackendConfig({ baseTempDir: tempDir });
    expect(config.port).toBe(0);

    let backendPid = 0;
    let launcherPid = 0;
    try {
      const backend = await startTestBackend(config);
      backendPid = backend.pid;
      launcherPid = backend.launcherPid;

      expect(backend.config.port).toBeGreaterThan(0);
      expect(backend.config.port).not.toBe(8000);
      expect(backend.diagnostics.pid).toBe(backend.pid);
      expect(backend.diagnostics.test_run_id).toBe(config.testRunId);
      expect(backend.diagnostics.database_identity).toBe(backend.expectedDatabaseIdentity);
      expect(backend.diagnostics.storage_identity).toBe(backend.expectedStorageIdentity);
      expect(backend.diagnostics.alembic_revision).toBe("0012_risk_intelligence");
      expect(isProcessRunning(backendPid)).toBe(true);

      await runTeardownWithCleanup({
        cleanupDatabase: () =>
          cleanupTestDatabase({
            dbPath: backend.dbPath,
            expectedDbPath: backend.dbPath,
            resources: createEmptyTrackedResources(),
          }),
        cleanupStorage: () =>
          cleanupTestStorage({
            storageRoot: backend.storageRoot,
            trackedKeys: [],
            removeStorageRoot: true,
          }),
        backend,
      });

      expect(isProcessRunning(backendPid)).toBe(false);
      expect(isProcessRunning(launcherPid)).toBe(false);
      expect(fs.existsSync(backend.dbPath)).toBe(false);
      expect(fs.existsSync(backend.storageRoot)).toBe(false);
    } finally {
      if (backendPid && isProcessRunning(backendPid)) {
        try {
          process.kill(backendPid, "SIGKILL");
        } catch {
          // ignore
        }
      }
      safeRemoveDir(tempDir);
    }
  });

  test("2. Wrong process PID responds -> startup rejected and child terminated", async () => {
    const tempDir = createTempDir("ci-wrong-pid-");
    const config = createTestBackendConfig({ baseTempDir: tempDir });
    fs.writeFileSync(config.dbPath, "");
    const expectedDbId = computeCanonicalPathIdentity("sqlite", config.dbPath);
    const expectedStorageId = computeCanonicalPathIdentity("dir", config.storageRoot);

    let spawnedChild: child_process.ChildProcess | null = null;
    const fakeServer = await startFakeDiagnosticsServer((req, res) => {
      if (req.url === "/api/__test/diagnostics") {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            test_run_id: config.testRunId,
            pid: 99999999,
            database_dialect: "sqlite",
            database_identity: expectedDbId,
            storage_identity: expectedStorageId,
            alembic_revision: "0012_risk_intelligence",
          }),
        );
        return;
      }
      res.writeHead(404).end();
    });

    try {
      await expect(
        startTestBackend(config, {
          skipDbInit: true,
          maxPortAttempts: 1,
          portSelector: async () => fakeServer.port,
          spawnBackendProcess: () => {
            spawnedChild = spawnIdleNodeProcess();
            return spawnedChild;
          },
        }),
      ).rejects.toThrow(BackendIdentityError);

      expect(spawnedChild).not.toBeNull();
      expect(isProcessRunning(spawnedChild!.pid!)).toBe(false);
    } finally {
      if (spawnedChild) await terminateChildProcess(spawnedChild);
      await fakeServer.close();
      safeRemoveDir(tempDir);
    }
  });

  test("2b. Non-test server returning 404 for diagnostics -> startup rejected", async () => {
    const tempDir = createTempDir("ci-dev-server-404-");
    const config = createTestBackendConfig({ baseTempDir: tempDir });
    fs.writeFileSync(config.dbPath, "");

    let spawnedChild: child_process.ChildProcess | null = null;
    const fakeDevServer = await startFakeDiagnosticsServer((req, res) => {
      if (req.url === "/api/contracts") {
        res.writeHead(200, { "Content-Type": "application/json" }).end("[]");
        return;
      }
      res.writeHead(404, { "Content-Type": "application/json" }).end('{"detail":"Not Found"}');
    });

    try {
      await expect(
        startTestBackend(config, {
          skipDbInit: true,
          maxPortAttempts: 1,
          portSelector: async () => fakeDevServer.port,
          spawnBackendProcess: () => {
            spawnedChild = spawnIdleNodeProcess();
            return spawnedChild;
          },
        }),
      ).rejects.toThrow(BackendIdentityError);

      expect(spawnedChild).not.toBeNull();
      expect(isProcessRunning(spawnedChild!.pid!)).toBe(false);
    } finally {
      if (spawnedChild) await terminateChildProcess(spawnedChild);
      await fakeDevServer.close();
      safeRemoveDir(tempDir);
    }
  });

  test("3. Wrong test-run identifier -> startup rejected", async () => {
    const tempDir = createTempDir("ci-wrong-run-");
    const config = createTestBackendConfig({ baseTempDir: tempDir });
    fs.writeFileSync(config.dbPath, "");
    const expectedDbId = computeCanonicalPathIdentity("sqlite", config.dbPath);
    const expectedStorageId = computeCanonicalPathIdentity("dir", config.storageRoot);

    let spawnedChild: child_process.ChildProcess | null = null;
    const fakeServer = await startFakeDiagnosticsServer((req, res) => {
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(
        JSON.stringify({
          test_run_id: "different-run-id",
          pid: spawnedChild?.pid,
          database_dialect: "sqlite",
          database_identity: expectedDbId,
          storage_identity: expectedStorageId,
          alembic_revision: "0012_risk_intelligence",
        }),
      );
    });

    try {
      await expect(
        startTestBackend(config, {
          skipDbInit: true,
          maxPortAttempts: 1,
          portSelector: async () => fakeServer.port,
          spawnBackendProcess: () => {
            spawnedChild = spawnIdleNodeProcess();
            return spawnedChild;
          },
        }),
      ).rejects.toThrow(BackendIdentityError);
      expect(isProcessRunning(spawnedChild!.pid!)).toBe(false);
    } finally {
      if (spawnedChild) await terminateChildProcess(spawnedChild);
      await fakeServer.close();
      safeRemoveDir(tempDir);
    }
  });

  test("4. Wrong database identity -> startup rejected", async () => {
    const tempDir = createTempDir("ci-wrong-db-");
    const config = createTestBackendConfig({ baseTempDir: tempDir });
    fs.writeFileSync(config.dbPath, "");
    const expectedStorageId = computeCanonicalPathIdentity("dir", config.storageRoot);

    let spawnedChild: child_process.ChildProcess | null = null;
    const fakeServer = await startFakeDiagnosticsServer((req, res) => {
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(
        JSON.stringify({
          test_run_id: config.testRunId,
          pid: spawnedChild?.pid,
          database_dialect: "sqlite",
          database_identity: "sqlite:sha256:wrongdbidentity",
          storage_identity: expectedStorageId,
          alembic_revision: "0012_risk_intelligence",
        }),
      );
    });

    try {
      await expect(
        startTestBackend(config, {
          skipDbInit: true,
          maxPortAttempts: 1,
          portSelector: async () => fakeServer.port,
          spawnBackendProcess: () => {
            spawnedChild = spawnIdleNodeProcess();
            return spawnedChild;
          },
        }),
      ).rejects.toThrow(BackendIdentityError);
      expect(isProcessRunning(spawnedChild!.pid!)).toBe(false);
    } finally {
      if (spawnedChild) await terminateChildProcess(spawnedChild);
      await fakeServer.close();
      safeRemoveDir(tempDir);
    }
  });

  test("5. Wrong storage identity -> startup rejected", async () => {
    const tempDir = createTempDir("ci-wrong-storage-");
    const config = createTestBackendConfig({ baseTempDir: tempDir });
    fs.writeFileSync(config.dbPath, "");
    const expectedDbId = computeCanonicalPathIdentity("sqlite", config.dbPath);

    let spawnedChild: child_process.ChildProcess | null = null;
    const fakeServer = await startFakeDiagnosticsServer((req, res) => {
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(
        JSON.stringify({
          test_run_id: config.testRunId,
          pid: spawnedChild?.pid,
          database_dialect: "sqlite",
          database_identity: expectedDbId,
          storage_identity: "dir:sha256:wrongstorageidentity",
          alembic_revision: "0012_risk_intelligence",
        }),
      );
    });

    try {
      await expect(
        startTestBackend(config, {
          skipDbInit: true,
          maxPortAttempts: 1,
          portSelector: async () => fakeServer.port,
          spawnBackendProcess: () => {
            spawnedChild = spawnIdleNodeProcess();
            return spawnedChild;
          },
        }),
      ).rejects.toThrow(BackendIdentityError);
      expect(isProcessRunning(spawnedChild!.pid!)).toBe(false);
    } finally {
      if (spawnedChild) await terminateChildProcess(spawnedChild);
      await fakeServer.close();
      safeRemoveDir(tempDir);
    }
  });

  test("6. Child backend fails to start -> test setup fails immediately", async () => {
    const tempDir = createTempDir("ci-fail-start-");
    const config = createTestBackendConfig({ baseTempDir: tempDir });
    fs.writeFileSync(config.dbPath, "");
    let spawnCount = 0;

    try {
      await expect(
        startTestBackend(config, {
          skipDbInit: true,
          maxPortAttempts: 5,
          startupTimeoutMs: 10000,
          spawnBackendProcess: () => {
            spawnCount += 1;
            return child_process.spawn(
              process.execPath,
              ["-e", 'console.error("ImportError: simulated startup crash"); process.exit(1);'],
              { stdio: ["ignore", "pipe", "pipe"] },
            );
          },
        }),
      ).rejects.toThrow(BackendStartupError);

      // Non-port startup failure must NOT trigger port-conflict retries
      expect(spawnCount).toBe(1);
    } finally {
      safeRemoveDir(tempDir);
    }
  });

  test("7. Port binding conflict triggers bounded retry and succeeds on next free port", async () => {
    const tempDir = createTempDir("ci-port-retry-");
    const config = createTestBackendConfig({ baseTempDir: tempDir });
    fs.writeFileSync(config.dbPath, "");

    const busyServer = net.createServer();
    const busyPort = await new Promise<number>((resolve, reject) => {
      busyServer.once("error", reject);
      busyServer.listen(0, "127.0.0.1", () => {
        const addr = busyServer.address();
        if (!addr || typeof addr === "string") reject(new Error("Bad addr"));
        else resolve(addr.port);
      });
    });

    const freePort = await allocateEphemeralPort("127.0.0.1");
    const spawnedPids: number[] = [];

    try {
      const backend = await startTestBackend(config, {
        skipDbInit: true,
        maxPortAttempts: 4,
        pollIntervalMs: 100,
        startupTimeoutMs: 5000,
        portSelector: async (attempt) => (attempt <= 2 ? busyPort : freePort),
        spawnBackendProcess: (port, cfg, env) => {
          const child = spawnControlledBackendProcess(port, cfg, env);
          if (child.pid) spawnedPids.push(child.pid);
          return child;
        },
      });

      expect(spawnedPids.length).toBe(3);
      expect(isProcessRunning(spawnedPids[0])).toBe(false);
      expect(isProcessRunning(spawnedPids[1])).toBe(false);
      expect(backend.config.port).toBe(freePort);
      expect(backend.diagnostics.pid).toBe(backend.pid);
      expect(isProcessRunning(backend.pid)).toBe(true);

      await terminateChildProcess(backend.process, { cleanupListeners: backend.cleanupListeners });
      expect(isProcessRunning(backend.pid)).toBe(false);
    } finally {
      await new Promise<void>((resolve) => busyServer.close(() => resolve()));
      safeRemoveDir(tempDir);
    }
  });

  test("8. Exhausted port retries fail visibly with PortBindingConflictError", async () => {
    const tempDir = createTempDir("ci-port-exhausted-");
    const config = createTestBackendConfig({ baseTempDir: tempDir });
    fs.writeFileSync(config.dbPath, "");

    const busyServer = net.createServer();
    const busyPort = await new Promise<number>((resolve, reject) => {
      busyServer.once("error", reject);
      busyServer.listen(0, "127.0.0.1", () => {
        const addr = busyServer.address();
        if (!addr || typeof addr === "string") reject(new Error("Bad addr"));
        else resolve(addr.port);
      });
    });

    const spawnedPids: number[] = [];
    try {
      await expect(
        startTestBackend(config, {
          skipDbInit: true,
          maxPortAttempts: 3,
          pollIntervalMs: 100,
          startupTimeoutMs: 5000,
          portSelector: async () => busyPort,
          spawnBackendProcess: (port, cfg, env) => {
            const child = spawnControlledBackendProcess(port, cfg, env);
            if (child.pid) spawnedPids.push(child.pid);
            return child;
          },
        }),
      ).rejects.toThrow(PortBindingConflictError);

      expect(spawnedPids.length).toBe(3);
      for (const pid of spawnedPids) {
        expect(isProcessRunning(pid)).toBe(false);
      }
    } finally {
      await new Promise<void>((resolve) => busyServer.close(() => resolve()));
      safeRemoveDir(tempDir);
    }
  });

  test("9a. Normal storage cleanup of multiple files, nested directories, and missing tracked file", () => {
    const tempDir = createTempDir("ci-storage-ok-");
    const storageRoot = path.join(tempDir, "storage");
    fs.mkdirSync(path.join(storageRoot, "contracts", "1"), { recursive: true });
    fs.mkdirSync(path.join(storageRoot, "contracts", "2"), { recursive: true });
    fs.mkdirSync(path.join(storageRoot, ".staging"), { recursive: true });

    const file1 = path.join(storageRoot, "contracts", "1", "doc1.pdf");
    const file2 = path.join(storageRoot, "contracts", "2", "doc2.pdf");
    fs.writeFileSync(file1, "pdf-1");
    fs.writeFileSync(file2, "pdf-2");

    try {
      const result = cleanupTestStorage({
        storageRoot,
        trackedKeys: [
          "contracts/1/doc1.pdf",
          "contracts/2/doc2.pdf",
          "contracts/2/already-missing.pdf",
        ],
        removeStorageRoot: true,
      });

      expect(result.deletedCount).toBe(2);
      expect(result.missingCount).toBe(1);
      expect(result.remainingCount).toBe(0);
      expect(result.storageRootRemoved).toBe(true);
      expect(fs.existsSync(storageRoot)).toBe(false);
    } finally {
      safeRemoveDir(tempDir);
    }
  });

  test("9b. Unexpected leftover storage file fails cleanup", () => {
    const tempDir = createTempDir("ci-storage-leftover-");
    const storageRoot = path.join(tempDir, "storage");
    fs.mkdirSync(path.join(storageRoot, "contracts", "1"), { recursive: true });

    fs.writeFileSync(path.join(storageRoot, "contracts", "1", "tracked.pdf"), "tracked");
    fs.writeFileSync(path.join(storageRoot, "contracts", "1", "unexpected.pdf"), "leftover");

    try {
      expect(() =>
        cleanupTestStorage({
          storageRoot,
          trackedKeys: ["contracts/1/tracked.pdf"],
          removeStorageRoot: true,
        }),
      ).toThrow(StorageCleanupError);

      expect(fs.existsSync(path.join(storageRoot, "contracts", "1", "unexpected.pdf"))).toBe(true);
    } finally {
      safeRemoveDir(tempDir);
    }
  });

  test("10. Storage deletion raises an error -> cleanup fails with affected path", () => {
    const tempDir = createTempDir("ci-storage-del-err-");
    const storageRoot = path.join(tempDir, "storage");
    fs.mkdirSync(path.join(storageRoot, "contracts", "1"), { recursive: true });
    const targetFile = path.join(storageRoot, "contracts", "1", "locked.pdf");
    fs.writeFileSync(targetFile, "SENSITIVE_PRIVATE_DOCUMENT_CONTENT");

    try {
      let caught: unknown = null;
      try {
        cleanupTestStorage({
          storageRoot,
          trackedKeys: ["contracts/1/locked.pdf"],
          unlinkFile: () => {
            throw new Error("EACCES: permission denied");
          },
        });
      } catch (err) {
        caught = err;
      }

      expect(caught).toBeInstanceOf(StorageCleanupError);
      const err = caught as StorageCleanupError;
      expect(err.message).toContain("EACCES: permission denied");
      expect(err.affectedPath).toBe(fs.realpathSync.native(targetFile));
      expect(err.message).not.toContain("SENSITIVE_PRIVATE_DOCUMENT_CONTENT");
    } finally {
      safeRemoveDir(tempDir);
    }
  });

  test("15. Path traversal is rejected and outside file is never deleted", () => {
    const tempDir = createTempDir("ci-storage-traversal-");
    const storageRoot = path.join(tempDir, "storage");
    fs.mkdirSync(storageRoot, { recursive: true });

    const outsideFile = path.join(tempDir, "outside-secret.pdf");
    fs.writeFileSync(outsideFile, "do-not-delete");

    try {
      expect(() =>
        cleanupTestStorage({
          storageRoot,
          trackedKeys: ["../outside-secret.pdf"],
        }),
      ).toThrow(PathTraversalError);
      expect(fs.existsSync(outsideFile)).toBe(true);
      expect(fs.readFileSync(outsideFile, "utf8")).toBe("do-not-delete");

      expect(() =>
        cleanupTestStorage({
          storageRoot,
          trackedKeys: [outsideFile],
        }),
      ).toThrow(PathTraversalError);
      expect(fs.existsSync(outsideFile)).toBe(true);
    } finally {
      safeRemoveDir(tempDir);
    }
  });

  // ============================================================
  // Symlink Security Tests
  // ============================================================

  function createSymlinkSync(target: string, linkPath: string): void {
    try {
      fs.symlinkSync(target, linkPath, "dir");
    } catch (err: unknown) {
      const errMsg = err instanceof Error ? err.message : String(err);
      // On Windows, creating symlinks often requires admin privileges or Developer Mode
      throw new Error(`Symlink creation failed (likely insufficient permissions): ${errMsg}`);
    }
  }

  function createJunctionSync(target: string, linkPath: string): void {
    if (process.platform !== "win32") {
      throw new Error("Junctions are only supported on Windows");
    }
    try {
      // Use cmd /c mklink /J for Windows junctions
      const result = spawnSync("cmd", ["/c", "mklink", "/J", linkPath, target], {
        stdio: "ignore",
      });
      if (result.status !== 0) {
        throw new Error(`mklink /J failed with status ${result.status}`);
      }
    } catch (err: unknown) {
      const errMsg = err instanceof Error ? err.message : String(err);
      throw new Error(`Junction creation failed: ${errMsg}`);
    }
  }

  test("16a. Normal nested file inside storage can be deleted", () => {
    const tempDir = createTempDir("ci-storage-normal-");
    const storageRoot = path.join(tempDir, "storage");
    fs.mkdirSync(path.join(storageRoot, "contracts", "1"), { recursive: true });

    const file1 = path.join(storageRoot, "contracts", "1", "doc1.pdf");
    fs.writeFileSync(file1, "pdf-1");

    try {
      const result = cleanupTestStorage({
        storageRoot,
        trackedKeys: ["contracts/1/doc1.pdf"],
        removeStorageRoot: true,
      });

      expect(result.deletedCount).toBe(1);
      expect(result.missingCount).toBe(0);
      expect(result.remainingCount).toBe(0);
      expect(result.storageRootRemoved).toBe(true);
      expect(fs.existsSync(storageRoot)).toBe(false);
    } finally {
      safeRemoveDir(tempDir);
    }
  });

  test("16b. Direct symlink pointing outside storage is rejected", () => {
    const tempDir = createTempDir("ci-symlink-outside-");
    const storageRoot = path.join(tempDir, "storage");
    fs.mkdirSync(storageRoot, { recursive: true });

    const outsideFile = path.join(tempDir, "outside-secret.pdf");
    fs.writeFileSync(outsideFile, "do-not-delete");

    try {
      // Create a symlink inside storage that points outside
      const linkPath = path.join(storageRoot, "link-to-outside.pdf");
      createSymlinkSync(outsideFile, linkPath);

      expect(() =>
        cleanupTestStorage({
          storageRoot,
          trackedKeys: ["link-to-outside.pdf"],
          removeStorageRoot: true,
        }),
      ).toThrow(PathTraversalError);

      // Outside file must remain untouched
      expect(fs.existsSync(outsideFile)).toBe(true);
      expect(fs.readFileSync(outsideFile, "utf8")).toBe("do-not-delete");
    } catch (err: unknown) {
      if (err instanceof Error && err.message.includes("Symlink creation failed")) {
        test.skip(true, `Symlink creation not available: ${err.message}`);
      } else {
        throw err;
      }
    } finally {
      safeRemoveDir(tempDir);
    }
  });

  test("16c. Intermediate directory symlink pointing outside storage is rejected", () => {
    const tempDir = createTempDir("ci-symlink-intermediate-");
    const storageRoot = path.join(tempDir, "storage");
    fs.mkdirSync(storageRoot, { recursive: true });

    const outsideDir = path.join(tempDir, "outside-data");
    fs.mkdirSync(outsideDir, { recursive: true });
    const outsideFile = path.join(outsideDir, "secret.pdf");
    fs.writeFileSync(outsideFile, "do-not-delete");

    try {
      // Create an intermediate directory that is a symlink to outside
      const intermediateLink = path.join(storageRoot, "external-link");
      createSymlinkSync(outsideDir, intermediateLink);

      // Create a tracked file that goes through the intermediate symlink
      // The tracked key references the file through the intermediate symlink
      // Note: We need to create a file at the target location for the symlink to resolve
      const targetFile = path.join(outsideDir, "tracked.pdf");
      fs.writeFileSync(targetFile, "tracked-content");

      // The tracked key goes through the intermediate symlink
      expect(() =>
        cleanupTestStorage({
          storageRoot,
          trackedKeys: ["external-link/tracked.pdf"],
          removeStorageRoot: true,
        }),
      ).toThrow(PathTraversalError);

      // Outside file must remain untouched
      expect(fs.existsSync(outsideFile)).toBe(true);
      expect(fs.readFileSync(outsideFile, "utf8")).toBe("do-not-delete");
      expect(fs.existsSync(targetFile)).toBe(true);
      expect(fs.readFileSync(targetFile, "utf8")).toBe("tracked-content");
    } catch (err: unknown) {
      if (err instanceof Error && err.message.includes("Symlink creation failed")) {
        test.skip(true, `Symlink creation not available: ${err.message}`);
      } else {
        throw err;
      }
    } finally {
      safeRemoveDir(tempDir);
    }
  });

  test("16d. Windows junction pointing outside storage is rejected (Windows only)", () => {
    if (process.platform !== "win32") {
      test.skip(true, "Junctions are only supported on Windows");
      return;
    }

    const tempDir = createTempDir("ci-junction-outside-");
    const storageRoot = path.join(tempDir, "storage");
    fs.mkdirSync(storageRoot, { recursive: true });

    const outsideDir = path.join(tempDir, "outside-data");
    fs.mkdirSync(outsideDir, { recursive: true });
    const outsideFile = path.join(outsideDir, "secret.pdf");
    fs.writeFileSync(outsideFile, "do-not-delete");

    try {
      // Create a junction inside storage that points outside
      const junctionLink = path.join(storageRoot, "junction-link");
      createJunctionSync(outsideDir, junctionLink);

      const targetFile = path.join(outsideDir, "tracked.pdf");
      fs.writeFileSync(targetFile, "tracked-content");

      expect(() =>
        cleanupTestStorage({
          storageRoot,
          trackedKeys: ["junction-link/tracked.pdf"],
          removeStorageRoot: true,
        }),
      ).toThrow(PathTraversalError);

      // Outside file must remain untouched
      expect(fs.existsSync(outsideFile)).toBe(true);
      expect(fs.readFileSync(outsideFile, "utf8")).toBe("do-not-delete");
      expect(fs.existsSync(targetFile)).toBe(true);
    } catch (err: unknown) {
      if (err instanceof Error && err.message.includes("Junction creation failed")) {
        test.skip(true, `Junction creation failed: ${err.message}`);
      } else {
        throw err;
      }
    } finally {
      safeRemoveDir(tempDir);
    }
  });

  test("16e. Outside target file remains untouched after rejection", () => {
    const tempDir = createTempDir("ci-outside-untouched-");
    const storageRoot = path.join(tempDir, "storage");
    fs.mkdirSync(storageRoot, { recursive: true });

    const outsideFile = path.join(tempDir, "outside-secret.pdf");
    fs.writeFileSync(outsideFile, "do-not-delete");

    try {
      const linkPath = path.join(storageRoot, "link.pdf");
      createSymlinkSync(outsideFile, linkPath);

      expect(() =>
        cleanupTestStorage({
          storageRoot,
          trackedKeys: ["link.pdf"],
          removeStorageRoot: true,
        }),
      ).toThrow(PathTraversalError);

      // Outside file must remain completely untouched
      expect(fs.existsSync(outsideFile)).toBe(true);
      expect(fs.readFileSync(outsideFile, "utf8")).toBe("do-not-delete");
      // Original file stats should be unchanged
      const stats = fs.statSync(outsideFile);
      expect(stats.isFile()).toBe(true);
    } catch (err: unknown) {
      if (err instanceof Error && err.message.includes("Symlink creation failed")) {
        test.skip(true, `Symlink creation not available: ${err.message}`);
      } else {
        throw err;
      }
    } finally {
      safeRemoveDir(tempDir);
    }
  });

  test("16f. Symlink pointing inside storage root is handled according to policy", () => {
    const tempDir = createTempDir("ci-symlink-inside-");
    const storageRoot = path.join(tempDir, "storage");
    fs.mkdirSync(path.join(storageRoot, "contracts", "1"), { recursive: true });
    fs.mkdirSync(path.join(storageRoot, "contracts", "2"), { recursive: true });

    // Create a real file
    const realFile = path.join(storageRoot, "contracts", "2", "real-doc.pdf");
    fs.writeFileSync(realFile, "real-content");

    try {
      // Create a symlink inside storage pointing to another location inside storage
      const linkPath = path.join(storageRoot, "contracts", "1", "link-to-real.pdf");
      createSymlinkSync(realFile, linkPath);

      // Cleanup should handle this - the symlink target is inside storage
      // Policy: Allow symlinks that stay within storage root
      const result = cleanupTestStorage({
        storageRoot,
        trackedKeys: ["contracts/1/link-to-real.pdf"],
        removeStorageRoot: true,
      });

      // Policy: Symlinks inside storage are followed and the target is deleted
      // The real file should be deleted (it was the target of the tracked symlink)
      expect(result.deletedCount).toBeGreaterThanOrEqual(1);
      expect(result.storageRootRemoved).toBe(true);
    } catch (err: unknown) {
      if (err instanceof Error && err.message.includes("Symlink creation failed")) {
        test.skip(true, `Symlink creation not available: ${err.message}`);
      } else {
        throw err;
      }
    } finally {
      safeRemoveDir(tempDir);
    }
  });

  test("11. Remaining database record after deletion -> cleanup fails", async () => {
    const tempDir = createTempDir("ci-db-rem-");
    const config = createTestBackendConfig({ baseTempDir: tempDir });
    await initializeTestDatabase(config);

    const sqlite3 = await import("sqlite3").then((m) => m.default);
    const db = new sqlite3.Database(config.dbPath);
    await new Promise<void>((resolve, reject) => {
      db.run(
        "INSERT INTO contracts (id, title, status) VALUES (101, 'Test Contract', 'Draft')",
        (err) => (err ? reject(err) : resolve()),
      );
    });
    await new Promise<void>((resolve) => db.close(() => resolve()));

    const resources = createEmptyTrackedResources();
    resources.contractIds.push(101);

    try {
      await expect(
        cleanupTestDatabase({
          dbPath: config.dbPath,
          expectedDbPath: config.dbPath,
          resources,
          beforeVerifyHook: async ({ run }) => {
            await run(
              "INSERT INTO contracts (id, title, status) VALUES (101, 'Remaining Row', 'Draft')",
            );
          },
        }),
      ).rejects.toThrow(DatabaseCleanupError);
    } finally {
      safeRemoveDir(tempDir);
    }
  });

  test("12. Database deletion raises an error -> cleanup fails", async () => {
    const tempDir = createTempDir("ci-db-err-");
    const config = createTestBackendConfig({ baseTempDir: tempDir });
    await initializeTestDatabase(config);

    const sqlite3 = await import("sqlite3").then((m) => m.default);
    const db = new sqlite3.Database(config.dbPath);
    await new Promise<void>((resolve, reject) => {
      db.serialize(() => {
        db.run("INSERT INTO contracts (id, title, status) VALUES (202, 'Locked Contract', 'Draft')");
        db.run(
          "CREATE TRIGGER block_contract_delete BEFORE DELETE ON contracts BEGIN SELECT RAISE(ABORT, 'simulated delete failure'); END;",
          (err) => (err ? reject(err) : resolve()),
        );
      });
    });
    await new Promise<void>((resolve) => db.close(() => resolve()));

    const resources = createEmptyTrackedResources();
    resources.contractIds.push(202);

    try {
      await expect(
        cleanupTestDatabase({
          dbPath: config.dbPath,
          expectedDbPath: config.dbPath,
          resources,
        }),
      ).rejects.toThrow(/simulated delete failure/);
    } finally {
      safeRemoveDir(tempDir);
    }
  });

  test("13. Cleanup fails before shutdown -> backend still stops cleanly", async () => {
    const tempDir = createTempDir("ci-teardown-cleanup-fail-");
    const config = createTestBackendConfig({ baseTempDir: tempDir });
    fs.writeFileSync(config.dbPath, "");

    const backend = await startTestBackend(config, {
      skipDbInit: true,
      pollIntervalMs: 100,
      spawnBackendProcess: (port, cfg, env) => spawnControlledBackendProcess(port, cfg, env),
    });

    expect(isProcessRunning(backend.pid)).toBe(true);

    try {
      await expect(
        runTeardownWithCleanup({
          cleanupDatabase: async () => {
            throw new DatabaseCleanupError("Simulated DB cleanup failure");
          },
          cleanupStorage: () => {
            throw new StorageCleanupError("Simulated storage cleanup failure");
          },
          backend,
        }),
      ).rejects.toThrow(/Simulated DB cleanup failure/);

      expect(isProcessRunning(backend.pid)).toBe(false);
    } finally {
      if (isProcessRunning(backend.pid)) {
        await terminateChildProcess(backend.process, { cleanupListeners: backend.cleanupListeners });
      }
      safeRemoveDir(tempDir);
    }
  });

  test("14. Integration assertion fails -> backend still stops and original error preserved", async () => {
    const tempDir = createTempDir("ci-teardown-assert-fail-");
    const config = createTestBackendConfig({ baseTempDir: tempDir });
    fs.writeFileSync(config.dbPath, "");

    const backend = await startTestBackend(config, {
      skipDbInit: true,
      pollIntervalMs: 100,
      spawnBackendProcess: (port, cfg, env) => spawnControlledBackendProcess(port, cfg, env),
    });

    expect(isProcessRunning(backend.pid)).toBe(true);

    try {
      await expect(
        runTeardownWithCleanup({
          initialError: new Error("Integration assertion failed: expected status 200"),
          cleanupStorage: () =>
            cleanupTestStorage({
              storageRoot: backend.storageRoot,
              trackedKeys: [],
              removeStorageRoot: true,
            }),
          backend,
        }),
      ).rejects.toThrow("Integration assertion failed: expected status 200");

      expect(isProcessRunning(backend.pid)).toBe(false);
      expect(fs.existsSync(backend.dbPath)).toBe(false);
      expect(fs.existsSync(backend.storageRoot)).toBe(false);
    } finally {
      if (isProcessRunning(backend.pid)) {
        await terminateChildProcess(backend.process, { cleanupListeners: backend.cleanupListeners });
      }
      safeRemoveDir(tempDir);
    }
  });

  test("16. Frontend proxy environment is configured for verified port and restored after teardown", () => {
    const original = process.env.BACKEND_API_URL;
    try {
      process.env.BACKEND_API_URL = "http://127.0.0.1:8000";
      const proxy = configureFrontendProxyEnv(54321);
      expect(proxy.backendApiUrl).toBe("http://127.0.0.1:54321");
      expect(process.env.BACKEND_API_URL).toBe("http://127.0.0.1:54321");

      proxy.restore();
      expect(process.env.BACKEND_API_URL).toBe("http://127.0.0.1:8000");
    } finally {
      if (original === undefined) {
        delete process.env.BACKEND_API_URL;
      } else {
        process.env.BACKEND_API_URL = original;
      }
    }
  });
});
