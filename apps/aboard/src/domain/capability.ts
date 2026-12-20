
export type WriteCapability = "write-capable" | "read-only";

export interface LaunchRestrictions {
  readonly denySubagents?: true;
  readonly denyWeb?: true;
  readonly deniedCommands?: readonly string[];
  readonly protectedPaths?: readonly string[];
}
