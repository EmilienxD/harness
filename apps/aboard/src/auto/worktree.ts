import { mkdir, readFile, rm, stat, writeFile } from "node:fs/promises";
import { dirname, isAbsolute, join, relative, resolve, sep } from "node:path";
import { autoRunMessage, type WorktreeSettings } from "../domain/auto-run.js";
import { isWorkingTreeClean, type GitClient } from "../git/client.js";
import { RunWorkspaceError, runWorkspacePath, samePath, setupCommandPath, hasSetupCommands, setupCommandLine, processSetupCommandRunner, type SetupCommandRunner } from "../git/worktree.js";
export * from "../git/worktree.js";

export interface RunWorkspace {
  readonly root: string;
  readonly git: GitClient;
  readonly protectedPaths: readonly string[];
  readonly writableRoots: readonly string[];
  readonly isolated: boolean;
  readonly keepAfterDrain: boolean;
}

export interface RunWorkspaceRequest {
  readonly runId: string;
  readonly sessionBranch: string;
  readonly base: string;
  readonly checkoutRoot?: string;
  readonly worktree?: WorktreeSettings;
  readonly prepared?: boolean;
}

export type RunWorkspaceOutcome =
  | "drained"
  | "interrupted";

export interface KeptRunWorkspace {
  readonly path: string;
  readonly reason: "kept-by-setting" | "left-for-the-user" | "removal-failed";
}

export interface RunWorkspaceProvider {
  isolates(): boolean;
  nextRoot(worktree: WorktreeSettings): string;
  prepare(request: RunWorkspaceRequest): Promise<RunWorkspace>;
  release(workspace: RunWorkspace, outcome: RunWorkspaceOutcome): Promise<KeptRunWorkspace | undefined>;
  removeRecorded?(root: string): Promise<boolean>;
}

export function isolationProtectedPaths(projectRoot: string): readonly string[] {
  return [resolve(projectRoot)];
}

export async function worktreeGitMetadataRoots(worktreeRoot: string, projectRoot: string): Promise<readonly string[]> {
  const pointer = await readFile(join(worktreeRoot, ".git"), "utf8");
  const match = /^gitdir:\s*(.+?)\s*$/iu.exec(pointer.trim());
  if (match?.[1] === undefined) throw new RunWorkspaceError(`The run checkout at ${worktreeRoot} has no valid linked-worktree .git pointer.`);
  const gitDirectory = resolve(worktreeRoot, match[1]);
  const commonDirectory = resolve(gitDirectory, (await readFile(join(gitDirectory, "commondir"), "utf8")).trim());
  let projectMetadata = join(projectRoot, ".git");
  if ((await stat(projectMetadata)).isFile()) {
    const projectPointer = /^gitdir:\s*(.+?)\s*$/iu.exec((await readFile(projectMetadata, "utf8")).trim());
    if (!projectPointer?.[1]) throw new RunWorkspaceError(`The project at ${projectRoot} has no valid Git pointer.`);
    const projectGitDirectory = resolve(projectRoot, projectPointer[1]);
    projectMetadata = resolve(projectGitDirectory, (await readFile(join(projectGitDirectory, "commondir"), "utf8")).trim());
  }
  if (!samePath(commonDirectory, projectMetadata)) {
    throw new RunWorkspaceError(`The run checkout at ${worktreeRoot} points outside the project's Git metadata.`);
  }
  return [
    gitDirectory,
    join(commonDirectory, "objects"),
    join(commonDirectory, "refs", "heads"),
    join(commonDirectory, "logs", "refs", "heads"),
    join(commonDirectory, "packed-refs"),
    join(commonDirectory, "packed-refs.lock"),
  ];
}

export interface WorktreeRunWorkspaceOptions {
  readonly workspaceRoot: string;
  readonly mainCheckoutRoot?: string;
  readonly git: GitClient;
  readonly gitFor: (cwd: string) => GitClient;
  readonly settings: () => WorktreeSettings;
  readonly notify: (message: string) => void;
  readonly log?: (message: string) => void;
  readonly platform?: NodeJS.Platform;
  readonly setup?: SetupCommandRunner;
  readonly readSetupFile?: (path: string) => Promise<string | undefined>;
  readonly resolveGitMetadataRoots?: (worktreeRoot: string, projectRoot: string) => Promise<readonly string[]>;
  readonly directories?: RunWorkspaceDirectories;
  readonly requireEnforceableIsolation?: (protectedPaths: readonly string[]) => Promise<void> | void;
}

export interface RunWorkspaceDirectories {
  exists(path: string): Promise<boolean>;
  create(path: string): Promise<void>;
  remove(path: string): Promise<void>;
}

const nodeDirectories: RunWorkspaceDirectories = {
  exists: async (path) => { try { await stat(path); return true; } catch { return false; } },
  create: async (path) => { await mkdir(path, { recursive: true }); },
  remove: (path) => rm(path, { recursive: true, force: true }),
};

export class WorktreeRunWorkspaces implements RunWorkspaceProvider {
  readonly #directories: RunWorkspaceDirectories;
  readonly #platform: NodeJS.Platform;
  readonly #setup: SetupCommandRunner;
  readonly #readSetupFile: (path: string) => Promise<string | undefined>;
  readonly #resolveGitMetadataRoots: (worktreeRoot: string, projectRoot: string) => Promise<readonly string[]>;

  public constructor(private readonly options: WorktreeRunWorkspaceOptions) {
    this.#directories = options.directories ?? nodeDirectories;
    this.#platform = options.platform ?? process.platform;
    this.#setup = options.setup ?? processSetupCommandRunner;
    this.#readSetupFile = options.readSetupFile
      ?? (async (path) => { try { return await readFile(path, "utf8"); } catch { return undefined; } });
    this.#resolveGitMetadataRoots = options.resolveGitMetadataRoots ?? worktreeGitMetadataRoots;
  }

  public isolates(): boolean {
    return this.options.settings().enabled;
  }

  async #requireEnforceableIsolation(protectedPaths: readonly string[]): Promise<void> {
    const require = this.options.requireEnforceableIsolation;
    if (require === undefined) return;
    try {
      await require(protectedPaths);
    } catch (error) {
      throw new RunWorkspaceError(
        `Aboard cannot isolate this run from ${protectedPaths.join(", ")}: ${error instanceof Error ? error.message : "the agent platform rejected the restriction"}`,
      );
    }
  }

  public nextRoot(worktree: WorktreeSettings): string {
    return runWorkspacePath({ workspaceRoot: this.options.mainCheckoutRoot ?? this.options.workspaceRoot, sourceRoot: this.options.workspaceRoot, root: worktree.root });
  }

  public async prepare(request: RunWorkspaceRequest): Promise<RunWorkspace> {
    const settings = request.worktree ?? this.options.settings();
    if (!settings.enabled) {
      return {
        root: this.options.workspaceRoot,
        git: this.options.git,
        protectedPaths: [],
        writableRoots: [],
        isolated: false,
        keepAfterDrain: false,
      };
    }
    const protectedPaths = isolationProtectedPaths(this.options.workspaceRoot);
    await this.#requireEnforceableIsolation(protectedPaths);
    const path = request.checkoutRoot ?? runWorkspacePath({
      workspaceRoot: this.options.mainCheckoutRoot ?? this.options.workspaceRoot,
      sourceRoot: this.options.workspaceRoot,
      root: settings.root,
    });
    const created = await this.#checkout(path, request);
    try {
      if (created) {
        await this.#runSetup(path, request, settings.setupTimeoutSeconds);
      }
      await this.#requireCleanCheckout(path, created);
    } catch (error) {
      if (created) await this.#discardFailedCheckout(path);
      throw error;
    }
    this.options.notify(autoRunMessage.workspace(path));
    return {
      root: path,
      git: this.options.gitFor(path),
      protectedPaths,
      writableRoots: await this.#resolveGitMetadataRoots(path, this.options.workspaceRoot),
      isolated: true,
      keepAfterDrain: settings.keep,
    };
  }

  public async release(workspace: RunWorkspace, outcome: RunWorkspaceOutcome): Promise<KeptRunWorkspace | undefined> {
    if (!workspace.isolated) return undefined;
    if (workspace.keepAfterDrain) return { path: workspace.root, reason: "kept-by-setting" };
    if (outcome === "interrupted") return { path: workspace.root, reason: "left-for-the-user" };
    try {
      await this.options.git.removeWorktree(workspace.root, true);
    } catch (error) {
      this.options.log?.(`auto-run could not remove its checkout at ${workspace.root}: ${describe(error)}`);
      return { path: workspace.root, reason: "removal-failed" };
    }
    await this.#directories.remove(workspace.root).catch(() => undefined);
    return undefined;
  }

  public async removeRecorded(root: string): Promise<boolean> {
    const registered = (await this.options.git.worktrees()).some((worktree) => samePath(worktree.path, root));
    if (!registered) return false;
    if (!isWorkingTreeClean(await this.options.gitFor(root).status())) return false;
    await this.options.git.removeWorktree(root, true);
    await this.#directories.remove(root).catch(() => undefined);
    return true;
  }

  async #checkout(path: string, request: RunWorkspaceRequest): Promise<boolean> {
    const existing = (await this.options.git.worktrees()).find((worktree) => samePath(worktree.path, path));
    if (existing !== undefined) {
      if (existing.branch !== request.sessionBranch) {
        const actual = existing.branch ?? "a detached HEAD";
        throw new RunWorkspaceError(
          `${path} is already registered for ${actual}, not this run's session branch ${request.sessionBranch}. Remove it, or point aboard.autoRun.worktree.root elsewhere.`,
        );
      }
      if (request.prepared === true) return false;
      await this.options.git.removeWorktree(path, true).catch((error: unknown) => {
        throw new RunWorkspaceError(
          `The incomplete run checkout at ${path} could not be removed before setup was retried: ${describe(error)}`,
        );
      });
      await this.#directories.remove(path).catch(() => undefined);
    }
    if (await this.#directories.exists(path)) {
      throw new RunWorkspaceError(
        `${path} already exists and is not a checkout of this repository. Remove it, or point aboard.autoRun.worktree.root elsewhere.`,
      );
    }
    await this.#directories.create(dirname(path));
    await this.options.git.fetch();
    if (await this.options.git.branchExists(request.sessionBranch)) {
      await this.options.git.addWorktree(path, request.sessionBranch);
      return true;
    }
    const startPoint = await this.options.git.branchExists(request.base)
      ? request.base
      : `origin/${request.base}`;
    await this.options.git.addWorktree(path, request.sessionBranch, startPoint);
    return true;
  }

  async #discardFailedCheckout(path: string): Promise<void> {
    try {
      await this.options.git.removeWorktree(path, true);
      await this.#directories.remove(path).catch(() => undefined);
    } catch (error) {
      this.options.log?.(`auto-run could not remove its incomplete checkout at ${path}: ${describe(error)}`);
    }
  }

  async #runSetup(path: string, request: RunWorkspaceRequest, setupTimeoutSeconds: number): Promise<void> {
    const relativePath = setupCommandPath(this.#platform);
    const script = join(this.options.workspaceRoot, ...relativePath.split("/"));
    const source = await this.#readSetupFile(script);
    if (source === undefined || !hasSetupCommands(source)) return;
    const { command, args } = setupCommandLine(script, this.#platform);
    this.options.notify(autoRunMessage.setup(relativePath));
    const timeoutMs = Math.max(1, setupTimeoutSeconds) * 1_000;
    try {
      await this.#setup.run({
        command,
        args,
        cwd: path,
        env: {
          ABOARD_SESSION_PATH: path,
          ABOARD_PROJECT_ROOT: this.options.workspaceRoot,
          ABOARD_SESSION_BRANCH: request.sessionBranch,
          ABOARD_RUN_ID: request.runId,
        },
        timeoutMs,
      });
    } catch (error) {
      throw new RunWorkspaceError(`${relativePath} failed in the run's checkout at ${path}: ${describe(error)}`);
    }
  }

  async #requireCleanCheckout(path: string, created: boolean): Promise<void> {
    if (!created) return;
    const status = await this.options.gitFor(path).status();
    if (status.entries.length === 0) return;
    const paths = status.entries.map((entry) => entry.path);
    throw new RunWorkspaceError(
      `${setupCommandPath(this.#platform)} left ${paths.length} uncommitted path(s) in the run's checkout (${paths.slice(0, 20).join(", ")}). Add them to .gitignore, or the run would commit them to the first issue's branch`,
    );
  }
}

function describe(error: unknown): string {
  return error instanceof Error ? error.message : "unknown error";
}
