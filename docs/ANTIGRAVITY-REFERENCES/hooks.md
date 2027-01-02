# Hooks

Available on: Antigravity App, Antigravity CLI, IDE extensions (VS Code, Visual Studio, Eclipse, JetBrains, Android Studio, Zed, Xcode), Antigravity IDE

Hooks run custom scripts or shell commands at deterministic checkpoints in Antigravity’s execution loop so you can gate risky commands, run linters, redact tool output, or inject context automatically. For guidance on when to use hooks versus [rules](/docs/rules) or [skills](/docs/skills), see [Extending Antigravity](/docs/learn/extending-antigravity/).

## Add your first hook

Hooks read JSON event data from `stdin` and print a JSON response to `stdout`. To run a formatter or linter after the agent runs a shell command:

1.  Create `.agents/hooks.json` in your workspace root:
    
    ```json
    {
      "my-linter-hook": {
        "PostToolUse": [
          {
            "matcher": "run_command",
            "hooks": [
              {
                "type": "command",
                "command": "node ./scripts/lint.js",
                "timeout": 10
              }
            ]
          }
        ]
      }
    }
    ```
    
2.  Create `.agents/scripts/lint.js` (relative `command` paths resolve relative to the directory containing `hooks.json`, which is `.agents/` here) to read the `stdin` JSON payload and print `{}` (or an event-specific JSON response) to `stdout`:
    
    ```js
    // .agents/scripts/lint.js
    let raw = '';
    process.stdin.on('data', (chunk) => {
      raw += chunk;
    });
    process.stdin.on('end', () => {
      const event = JSON.parse(raw);
      // Inspect event.toolCall.name, event.toolCall.args, or event.result here.
      console.log(JSON.stringify({}));
    });
    ```
    

Using a cross-platform command such as `node ./scripts/lint.js` ensures the hook works on macOS, Linux, and Windows.

## Lifecycle events at a glance

Antigravity fires hooks at six points in the execution loop:

| Event | When it runs | Matcher target | Key stdout fields |
| --- | --- | --- | --- |
| [`SessionStart`](#sessionstart) | Once when a session starts, before the first model call. | Ignored | `injectSteps` |
| [`PreToolUse`](#pretooluse) | Before a tool executes. | Tool name regex (for example, `run_command`) | `decision`, `reason`, `overwrite`, `permissionOverrides` |
| [`PostToolUse`](#posttooluse) | After a tool completes. | Tool name regex | `overwriteResult` |
| [`PreInvocation`](#preinvocation) | Before each model invocation. | Ignored | `injectSteps`, `terminationBehavior` |
| [`PostInvocation`](#postinvocation) | Immediately after each model invocation. | Ignored | `injectSteps`, `terminationBehavior` |
| [`Stop`](#stop) | When the execution loop terminates. | Ignored | `decision` (`"continue"`), `reason` |

## Where hooks are configured

Select your surface to see where Antigravity loads `hooks.json` and how `<app_data_dir>` resolves in hook payloads:

### Antigravity App

*   **Workspace level**: `.agents/hooks.json` in your workspace root. Blocked in Restricted Mode until you trust every folder in the project (see [Workspace trust](/docs/workspace-trust)).
*   **Global level**: `~/.gemini/config/hooks.json`.
*   **Plugin level**: Packaged inside an installed plugin’s `hooks.json` file (managed from **Plugins** > **Installed**).
*   **`<app_data_dir>`**: Resolves to `~/.gemini/antigravity`.

### Antigravity CLI

*   **Workspace level**: `.agents/hooks.json` at your project root.
*   **Global level**: `~/.gemini/config/hooks.json`. Hooks in `~/.gemini/antigravity-cli/settings.json` aren’t loaded.
*   **Plugin level**: Packaged inside an installed plugin’s `hooks.json` file.
*   **Inspect active hooks**: Run `/hooks` in the interactive TUI.
*   **`<app_data_dir>`**: Resolves to `~/.gemini/antigravity-cli`.

ACP-based IDE integrations (JetBrains IDEs, Android Studio, Zed, and custom `agy acp` clients) use the same hook locations and execution model; see [ACP hooks](/docs/ide/extensions/acp#hooks).

### Antigravity IDE

*   **Workspace level**: `.agents/hooks.json` in your open project.
*   **Global level**: `~/.gemini/config/hooks.json`.
*   **Manage active hooks**: Open **…** > **Customizations** > **Hooks** in the agent side panel.
*   **`<app_data_dir>`**: Resolves to `~/.gemini/antigravity-ide`.

## Schema and file format

Note

This page documents Antigravity’s native `hooks.json` format. If you build a cross-client plugin targeting the Agent Plugins 1.1.0 specification (`https://agent-plugins.org/schemas/1.1.0/hooks.schema.json`), Antigravity App also supports its portable `hooks.json` format (`SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, and `Stop`). See [Portable hooks](/docs/build-plugins#portable-hooks-hooksjson-110) for the schema, payload contract, and limitations.

A `hooks.json` file maps named hook definitions to one or more lifecycle events. `PreToolUse` and `PostToolUse` wrap handlers in `{ "matcher", "hooks" }` groups; `SessionStart`, `PreInvocation`, `PostInvocation`, and `Stop` list handler objects directly under the event key:

```json
{
  "my-linter-hook": {
    "PostToolUse": [
      {
        "matcher": "run_command",
        "hooks": [
          {
            "type": "command",
            "command": "./scripts/lint.sh",
            "timeout": 10
          }
        ]
      }
    ]
  },
  "safety-gate": {
    "enabled": false,
    "PreToolUse": [
      {
        "matcher": "run_command",
        "hooks": [
          {
            "command": "./scripts/safety-check.sh"
          }
        ]
      }
    ]
  },
  "reminder": {
    "PreInvocation": [
      {
        "type": "command",
        "command": "./scripts/reminder.sh"
      }
    ]
  },
  "session-init": {
    "SessionStart": [
      {
        "type": "command",
        "command": "./scripts/init-env.sh"
      }
    ]
  }
}
```

### Hook definition fields

Each top-level entry in `hooks.json` supports these fields:

| Field | Type | Description |
| --- | --- | --- |
| `enabled` | boolean | Optional. Set to `false` to disable the hook without removing it. Defaults to `true`. |
| `SessionStart` | array | Handler objects that run once when a conversation session starts, before the first model invocation. |
| `PreToolUse` | array | Matcher groups that run before a tool executes. |
| `PostToolUse` | array | Matcher groups that run after a tool completes. |
| `PreInvocation` | array | Handler objects that run before Antigravity calls the model. |
| `PostInvocation` | array | Handler objects that run immediately after each model invocation completes. |
| `Stop` | array | Handler objects that run when the execution loop terminates. |

### Hook handler configuration

Each handler object supports these fields:

| Field | Type | Description |
| --- | --- | --- |
| `type` | string | Optional. Only `"command"` is supported. Defaults to `"command"`. |
| `command` | string | Required. The shell command to execute. Antigravity runs it through `sh` on macOS and Linux and through `cmd.exe` on Windows. |
| `timeout` | integer | Optional. Timeout in seconds. Defaults to `30`. |

Note

On Windows, `cmd.exe` can’t run shell scripts such as `./scripts/lint.sh`. To share a hook across operating systems, use a command that runs on every target platform, such as `node ./scripts/lint.js`.

### Tool matchers

For `PreToolUse` and `PostToolUse`, set `matcher` to a regular expression matching the tool names that should trigger the hook:

*   `""` or `"*"`: Match all tools.
*   `"run_command"`: Match `run_command` exactly.
*   `"run_command|read_file"`: Match either tool.
*   `"call_mcp_tool|mcp_.*"`: Match both default lazy-loaded MCP tool calls (`call_mcp_tool`) and eager MCP tools (`mcp_<server>_<tool>`).
*   `"browser_.*"`: Match any tool starting with `browser_`.

Note

Hook matchers compare against the active tool name verbatim (`read_file`, `write_file`, `edit_file`) and don’t rewrite retired legacy names (`view_file`, `write_to_file`, `replace_file_content`). For `SessionStart`, `PreInvocation`, `PostInvocation`, and `Stop`, list handlers directly under the event key; any `matcher` field is ignored.

**View standard tool names and arguments for matchers:**

**File and directory operations**

*   **`read_file`**: Read the contents of a file. Arguments: `Path`, `StartLine` (optional), `EndLine` (optional), `ByteOffset` (optional).
*   **`write_file`**: Create, overwrite, or append to a file. Arguments: `Path`, `Content`, `Overwrite` (optional), `Append` (optional), `ArtifactMetadata` (optional).
*   **`edit_file`**: Replace text in an existing file. Arguments: `Path`, `Target`, `Replacement`, `ArtifactMetadata` (optional).

**Search and research**

*   **`search_web`**: Perform a general web search. Arguments: `query`, `domain` (optional).

**System and execution**

*   **`run_command`**: Execute a shell command. Arguments: `CommandLine`, `WaitMsBeforeAsync`, `IsDaemon` (optional), `BypassSandbox` (optional), `NotificationTimeoutSeconds` (optional), `toolSummary`.
*   **`manage_task`**: Interact with background tasks. Arguments: `Action` (`'list'`, `'kill'`, `'status'`, `'send_input'`), `TaskId` (optional), `Input` (optional).
*   **`schedule`**: Set timers or recurring cron jobs. Arguments: `DurationSeconds` (optional), `CronExpression` (optional), `MaxIterations` (optional), `TimerCondition` (optional), `Prompt`, `IsDaemon` (optional), `ExactTiming` (optional).
*   **`call_mcp_tool`**: Call a default lazy-loaded MCP tool (MCP tools configured with `"eager": true` invoke `mcp_<server>_<tool>` directly instead). Arguments: `ServerName`, `ToolName`, `Arguments`.
*   **`list_resources`**: List available resources from an MCP server. Arguments: `ServerName`.
*   **`read_resource`**: Read a resource from an MCP server. Arguments: `ServerName`, `Uri`.

**Agent collaboration**

*   **`invoke_subagent`**: Spawn specialized subagents. Arguments: `Subagents` (array of specs with `Prompt`, `Role`, `TypeName`, `Workspace` (optional)).
*   **`define_subagent`**: Create a custom subagent. Arguments: `name`, `description`, `system_prompt`, `enable_mcp_tools` (optional), `enable_write_tools` (optional), `enable_subagent_tools` (optional).
*   **`send_message`**: Communicate with other agents. Arguments: `Recipient`, `Message`.
*   **`manage_subagents`**: List or terminate active subagents. Arguments: `Action` (`'list'`, `'kill'`, `'kill_all'`), `ConversationIds` (optional).

**Interaction and media**

*   **`ask_question`**: Ask multiple-choice questions. Arguments: `questions` (array of questions with `question`, `options`, `is_multi_select`).
*   **`generate_image`**: Create or edit images. Arguments: `Prompt`, `ImageName`, `ImagePaths` (optional).

## Timeouts and failure behavior

Every hook handler is bounded by its `timeout` (default `30` seconds). Antigravity treats policy decisions and execution failures differently:

*   **Policy decisions (exit `0`)**: To block a tool call in `PreToolUse`, stop a turn in `PreInvocation` or `PostInvocation`, or keep the loop running in `Stop`, your hook must exit with code `0` and write valid JSON to `stdout`.
*   **Execution failures (fail open)**: For user and workspace `hooks.json` hooks across all event types (including `PreToolUse`), execution failures are logged and ignored so the agent continues as if the hook produced no output. Execution failures include a missing or non-executable binary, a non-zero exit code, a timeout, invalid JSON output, or an unrecognized `decision` string in `PreToolUse`.

Safety gates must exit 0 with a deny decision

Because user and workspace `PreToolUse` hooks fail open on execution errors, a crashing or timed-out script doesn’t block the tool call. If your hook enforces a safety gate, wrap it so internal errors or missing dependencies still exit `0` and print `{"decision": "deny", "reason": "..."}` to `stdout`. Organization-required `PreToolUse` hooks configured by enterprise administrators remain fail-closed.

## Input and output contract

Hooks receive JSON input on `stdin` and return JSON output on `stdout` using camelCase field names.

### Common input fields

Every hook receives these system metadata fields on `stdin`:

| Field | Type | Description |
| --- | --- | --- |
| `conversationId` | string | The unique UUID of the active agent conversation. |
| `workspacePaths` | array of strings | Absolute directory paths representing your mounted workspaces. |
| `transcriptPath` | string | The absolute path to the persistent `transcript.jsonl` conversation logs.  
This file lives in `<app_data_dir>/brain/<conversationId>/.system_generated/logs/transcript.jsonl` where `<app_data_dir>` is:
*   `~/.gemini/antigravity` for the Antigravity App
*   `~/.gemini/antigravity-cli` for Antigravity CLI
*   `~/.gemini/antigravity-ide` for Antigravity IDE

 |
| `artifactDirectoryPath` | string | The absolute path to the directory containing all conversation artifacts and screenshots. |
| `modelName` | string | The name or identifier of the model handling the invocation (for example, `gemini-3.6-flash-medium`). |
| `lastUserInput` | string | The most recent user prompt in the conversation. |
| `hookEventName` | string | The hook event being run, as written in `hooks.json` (for example, `"PreToolUse"`). |
| `cwd` | string | The agent’s default working directory for commands (not the hook process’s working directory). Empty when the conversation has no workspace. |
| `rootConversationId` | string | The ID of the top-level conversation. In a subagent, this is the ID of the top-level conversation it belongs to, so you can treat a conversation and all of its subagents as one unit. Equal to `conversationId` in a top-level conversation. |

* * *

### `SessionStart`

Fires once when a conversation session starts, before the first model invocation.

**Input (stdin):** Receives the [common input fields](#common-input-fields) only.

**Output (stdout):**

| Field | Type | Description |
| --- | --- | --- |
| `injectSteps` | array of objects | Optional. Steps to inject into the conversation trajectory at session start (same schema as [`PreInvocation`](#preinvocation) `injectSteps`). |

**Example `SessionStart` stdin and stdout payloads:**

Input (`stdin`):

```json
{
  "hookEventName": "SessionStart",
  "cwd": "/workspace/project",
  "conversationId": "ec33ebf9-0cba-4100-8142-c61503f6c587",
  "workspacePaths": ["/workspace/project"],
  "transcriptPath": "~/.gemini/antigravity/brain/ec33ebf9-0cba-4100-8142-c61503f6c587/.system_generated/logs/transcript.jsonl",
  "artifactDirectoryPath": "~/.gemini/antigravity/brain/ec33ebf9-0cba-4100-8142-c61503f6c587",
  "modelName": "gemini-3.6-flash-medium"
}
```

Output (`stdout`):

```json
{
  "injectSteps": [
    {
      "systemMessage": {
        "systemMessage": "Environment initialized for workspace /workspace/project"
      }
    }
  ]
}
```

* * *

### `PreToolUse`

Fires before a tool executes.

**Input (stdin):** Includes the [common input fields](#common-input-fields) plus these event-specific fields:

| Field | Type | Description |
| --- | --- | --- |
| `toolCall` | object | Details of the proposed tool call. |
| `toolCall.id` | string | Tool call ID, matching the `id` sent to `PostToolUse` for the same call. |
| `toolCall.name` | string | Name of the tool being executed (for example, `run_command`). |
| `toolCall.args` | object | Arguments passed to the tool call. |
| `stepIdx` | integer | 0-based index of the step in the trajectory. |

**Output (stdout):**

| Field | Type | Description |
| --- | --- | --- |
| `decision` | string | Optional. Defaults to `"allow"` when omitted (for example, `{}` or a payload setting only `overwrite` or `reason`). Controls how the tool call is gated:  
\- `"allow"`: Passes evaluation to remaining hooks and normal permission checks.  
\- `"auto_approve"`: Automatically approves the tool call when the default policy would otherwise prompt, while honoring explicit user-configured rules.  
\- `"deny"`: Hard blocks execution immediately.  
\- `"ask"`: Prompts you for approval, respecting “Always Allow” settings.  
\- `"force_ask"`: Always prompts you for approval, ignoring cached permissions.  
\- `"deny_unless_prior_grant"`: Denies execution unless the resource was previously approved in a prior grant. |
| `reason` | string | Optional. Explanation shown to the agent or to you for the decision. |
| `overwrite` | object | Optional. Replacement arguments shallow-merged at the top level into `toolCall.args` before execution. When arguments change, a notice naming the modified keys is prepended to the tool result. |
| `permissionOverrides` | array of strings | Optional. Resource strings (for example, `["read_file(/path)", "command(args)"]`) to override default tool permissions. |

`"allow"` in `PreToolUse` is a pass-through, not auto-approval

Returning `{"decision": "allow"}` (or omitting `decision`) doesn’t approve the tool call without prompting—it passes evaluation on to the next hook and your normal permission policy. To approve a tool call without prompting when the default policy would otherwise ask (while still honoring explicit user rules), return `{"decision": "auto_approve"}`.

This differs from `permissions.allow` in `settings.json` (and the **Allow list** in **Settings** > **Permissions**), where allow rules approve matching actions without prompting. See [Permissions](/docs/permissions/) for rule syntax and precedence.

**Example `PreToolUse` stdin and stdout payloads:**

Input (`stdin`):

```json
{
  "toolCall": {
    "id": "toolu_01",
    "name": "run_command",
    "args": {
      "CommandLine": "npm test",
      "WaitMsBeforeAsync": 5000
    }
  },
  "stepIdx": 19,
  "hookEventName": "PreToolUse",
  "cwd": "/workspace/project",
  "conversationId": "ec33ebf9-0cba-4100-8142-c61503f6c587",
  "workspacePaths": ["/workspace/project"],
  "transcriptPath": "~/.gemini/antigravity/brain/ec33ebf9-0cba-4100-8142-c61503f6c587/.system_generated/logs/transcript.jsonl",
  "artifactDirectoryPath": "~/.gemini/antigravity/brain/ec33ebf9-0cba-4100-8142-c61503f6c587",
  "modelName": "gemini-3.6-flash-medium"
}
```

Output (`stdout`):

```json
{
  "decision": "ask",
  "reason": "Requires confirmation for test execution.",
  "permissionOverrides": ["command(npm test)"]
}
```

* * *

### `PostToolUse`

Fires after a tool completes.

**Input (stdin):** Includes the [common input fields](#common-input-fields) plus these event-specific fields:

| Field | Type | Description |
| --- | --- | --- |
| `toolCall` | object | Details of the executed tool call (`id`, `name`, and `args`). |
| `stepIdx` | integer | 0-based index of the completed step. |
| `result` | string | Text output of the tool call, or empty for tools that return no text. If an earlier `PostToolUse` hook replaced the output, this contains the replaced text. |
| `error` | string | Optional. Runtime error message if the tool call failed; empty if successful. |

**Output (stdout):** Return `{}` to leave tool output unchanged, or set `overwriteResult` to replace it:

| Field | Type | Description |
| --- | --- | --- |
| `overwriteResult` | string | Optional. Replaces the tool output before the agent sees it (for example, to redact a secret). Set to `""` to remove the output entirely. When multiple `PostToolUse` hooks match the same call, each receives the updated output and the last hook that sets this field wins. |

**Example `PostToolUse` stdin and stdout payloads:**

Input (`stdin`):

```json
{
  "toolCall": {
    "id": "toolu_01",
    "name": "run_command",
    "args": {
      "CommandLine": "printenv API_TOKEN",
      "WaitMsBeforeAsync": 5000
    }
  },
  "stepIdx": 5,
  "result": "Command exited with code 0.\n\nCommand output:\nexample-token-123\n",
  "error": "",
  "hookEventName": "PostToolUse",
  "cwd": "/workspace/project",
  "conversationId": "ec33ebf9-0cba-4100-8142-c61503f6c587",
  "rootConversationId": "ec33ebf9-0cba-4100-8142-c61503f6c587",
  "workspacePaths": ["/workspace/project"],
  "transcriptPath": "~/.gemini/antigravity/brain/ec33ebf9-0cba-4100-8142-c61503f6c587/.system_generated/logs/transcript.jsonl",
  "artifactDirectoryPath": "~/.gemini/antigravity/brain/ec33ebf9-0cba-4100-8142-c61503f6c587",
  "modelName": "gemini-3.6-flash-medium"
}
```

Output (`stdout`) to redact the tool output (or `{}` to keep it unchanged):

```json
{
  "overwriteResult": "[API token redacted by hook]"
}
```

* * *

### `PreInvocation`

Fires before the model is called.

**Input (stdin):** Includes the [common input fields](#common-input-fields) plus these event-specific fields:

| Field | Type | Description |
| --- | --- | --- |
| `invocationNum` | integer | 0-indexed sequence number of the model invocation (first invocation is `0`). |
| `initialNumSteps` | integer | Number of steps in the trajectory. |

**Output (stdout):**

| Field | Type | Description |
| --- | --- | --- |
| `injectSteps` | array of objects | Optional. Steps to inject into the conversation trajectory before calling the model. |
| `terminationBehavior` | string | Optional. Controls execution flow before calling the model:  
\- `"terminate"`: Stops execution immediately before calling the model (pair with an injected `errorMessage` to show a block message).  
\- `""` (or omitted): Proceeds to the model call (default). |

Each object in `injectSteps` accepts one of these keys:

*   **`systemMessage`** (object): Out-of-band system instruction for the agent, with its own `systemMessage` string and optional `metadata` (for example, `{"systemMessage": {"systemMessage": "Remember to lint", "metadata": {"source": "policy"}}}`).
*   **`userMessage`** (string): Message from you.
*   **`ephemeralMessage`** (string): **Deprecated.** Use `systemMessage` instead.
*   **`errorMessage`** (object): Displays an error message without sending it to the model (for example, `{"userMessage": "Prompt blocked by policy."}`). Marks the turn as errored with a non-zero exit code in non-interactive `-p` mode; doesn’t stop execution unless paired with `"terminationBehavior": "terminate"`.

Injected steps stay in the conversation

Injected `systemMessage` and `userMessage` steps remain in the conversation history for later turns. If your hook runs on every `PreInvocation`, inject a message only when its content changes so repeated injections don’t fill the context window.

**Example `PreInvocation` stdin and stdout payloads:**

Input (`stdin`):

```json
{
  "invocationNum": 3,
  "initialNumSteps": 10,
  "hookEventName": "PreInvocation",
  "cwd": "/workspace/project",
  "conversationId": "ec33ebf9-0cba-4100-8142-c61503f6c587",
  "workspacePaths": ["/workspace/project"],
  "transcriptPath": "~/.gemini/antigravity/brain/ec33ebf9-0cba-4100-8142-c61503f6c587/.system_generated/logs/transcript.jsonl",
  "artifactDirectoryPath": "~/.gemini/antigravity/brain/ec33ebf9-0cba-4100-8142-c61503f6c587",
  "modelName": "gemini-3.6-flash-medium",
  "lastUserInput": "Fix the failing unit test"
}
```

Output (`stdout`) to inject a reminder:

```json
{
  "injectSteps": [
    {
      "systemMessage": {
        "systemMessage": "Remember to lint"
      }
    }
  ]
}
```

Output (`stdout`) to block a prompt before calling the model:

```json
{
  "injectSteps": [
    {
      "errorMessage": {
        "userMessage": "Prompt blocked by policy."
      }
    }
  ],
  "terminationBehavior": "terminate"
}
```

* * *

### `PostInvocation`

Fires immediately after each model invocation completes.

**Input (stdin):** Same fields as [`PreInvocation`](#preinvocation) (`invocationNum`, `initialNumSteps`, and the common fields), with `"hookEventName": "PostInvocation"`.

**Output (stdout):**

| Field | Type | Description |
| --- | --- | --- |
| `injectSteps` | array of objects | Optional. Steps to inject after the invocation completes (same schema as [`PreInvocation`](#preinvocation) `injectSteps`). |
| `terminationBehavior` | string | Optional. Controls execution flow after injection:  
\- `"force_continue"`: Forces the loop to continue.  
\- `"terminate"`: Forces the loop to terminate.  
\- `""` (or omitted): Default behavior. |

**Example `PostInvocation` stdout payload:**

Input (`stdin`) uses the same structure as `PreInvocation` with `"hookEventName": "PostInvocation"`.

Output (`stdout`):

```json
{
  "injectSteps": [],
  "terminationBehavior": ""
}
```

* * *

### `Stop`

Fires when the execution loop terminates.

**Input (stdin):** Includes the [common input fields](#common-input-fields) plus these event-specific fields:

| Field | Type | Description |
| --- | --- | --- |
| `executionNum` | integer | Sequence number of the execution attempt. |
| `terminationReason` | string | Why the execution loop stopped: `"NO_TOOL_CALL"`, `"MAX_INVOCATIONS"`, `"MAX_FORCED_INVOCATIONS"`, `"MAX_TOKEN_BUDGET_EXCEEDED"`, `"ERROR"`, `"USER_CANCELED"`, `"TERMINAL_STEP_TYPE"`, `"TERMINAL_CUSTOM_HOOK"`, or `"INJECTED_RESPONSE"`. |
| `error` | string | Optional. Error message if termination was caused by a system error. |
| `fullyIdle` | boolean | **Required.** `true` if the agent is completely finished and all background commands or asynchronous tasks have completed; `false` if active background tasks are still running. |
| `continuationActive` | boolean | `true` when this turn is already a continuation triggered by an earlier `Stop` hook (`executionNum > 0`). Check this field before returning `{"decision": "continue"}` to avoid infinite loops. |

**Output (stdout):**

| Field | Type | Description |
| --- | --- | --- |
| `decision` | string | **Required.** Set to `"continue"` to prevent the agent from stopping and re-enter the execution loop. Any other value allows the stop. |
| `reason` | string | Optional. When `decision` is `"continue"`, Antigravity injects this message as a system message into the conversation. |

**Example `Stop` stdin and stdout payloads:**

Input (`stdin`):

```json
{
  "executionNum": 0,
  "terminationReason": "NO_TOOL_CALL",
  "error": "",
  "fullyIdle": true,
  "continuationActive": false,
  "hookEventName": "Stop",
  "cwd": "/workspace/project",
  "conversationId": "ec33ebf9-0cba-4100-8142-c61503f6c587",
  "workspacePaths": ["/workspace/project"],
  "transcriptPath": "~/.gemini/antigravity/brain/ec33ebf9-0cba-4100-8142-c61503f6c587/.system_generated/logs/transcript.jsonl",
  "artifactDirectoryPath": "~/.gemini/antigravity/brain/ec33ebf9-0cba-4100-8142-c61503f6c587",
  "modelName": "gemini-3.6-flash-medium"
}
```

Output (`stdout`):

```json
{
  "decision": "continue",
  "reason": "Not done yet"
}
```

## Next steps

*   [Extending Antigravity](/docs/learn/extending-antigravity/): Compare hooks with rules, skills, MCP servers, and plugins.
*   [Permissions](/docs/permissions/): Configure allow and deny rules in `settings.json` alongside `PreToolUse` hooks.
*   [Build plugins](/docs/build-plugins#portable-hooks-hooksjson-110): Package hooks inside shareable plugins, including the portable Agent Plugins 1.1.0 `hooks.json` format.
*   [Rules](/docs/rules): Add persistent coding standards and constraints to the agent prompt.
*   [ACP hooks](/docs/ide/extensions/acp#hooks): Use hooks in JetBrains IDEs, Android Studio, Zed, and custom `agy acp` clients.