import { mkdtemp, realpath } from "node:fs/promises";

export async function canonicalMkdtemp(prefix: string): Promise<string> {
  return realpath(await mkdtemp(prefix));
}
