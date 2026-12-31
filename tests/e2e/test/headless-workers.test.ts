import { test } from "node:test";
import { runHeadlessWorkers } from "../tools/headless-workers/run.js";

test("installed worker CLI: native child sessions settle and resume independently", {timeout:240_000}, runHeadlessWorkers);
