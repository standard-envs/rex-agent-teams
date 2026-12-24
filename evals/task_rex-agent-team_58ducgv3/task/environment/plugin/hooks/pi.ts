// The team's hooks in a Pi seat, which takes extensions instead of hook commands: pi -e pi.ts
// Each handler calls the same script the other CLIs run.
import { spawnSync } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const RUN = join(dirname(fileURLToPath(import.meta.url)), "run");


function hook(script: string, ctx: any, more: object = {}): any {
  const input = JSON.stringify({
    session_id: ctx.sessionManager.getSessionId(),
    transcript_path: ctx.sessionManager.getSessionFile(),
    cwd: ctx.cwd,
    ...more,
  });
  // no output limit: past Node's 1 MiB the hook is killed, and Pi keeps a result whose secrets it would hide
  const env = { ...process.env, TEAM_CLI: "pi" }; // so the hooks know this is no Claude Code
  const ran = spawnSync(RUN, [script], { input, env, encoding: "utf8", timeout: 30000, maxBuffer: Infinity });
  if (ran.status !== 0) throw new Error(`${script} did not run: ${ran.error ?? ran.stderr}`); // Pi then blocks the tool
  return ran.stdout ? JSON.parse(ran.stdout) : {}; // or it had nothing to say
}

export default function (pi: any) {
  if (!process.env.TEAM_RUN) return;
  let told = ""; // the session that was told its seat: a new one has forgotten, and is recorded
  let again = false;
  const tool = (event: any) => ({ tool_name: event.toolName, tool_input: event.input });

  pi.on("session_compact", () => { told = ""; });

  pi.on("before_agent_start", (_event: any, ctx: any) => {
    again = false;
    const session = String(ctx.sessionManager.getSessionId());
    if (told === session) return;
    const text = hook("team_start.py", ctx).hookSpecificOutput?.additionalContext;
    told = session;
    if (text) return { message: { customType: "agent-team", content: text, display: true } };
  });

  pi.on("input", (event: any, ctx: any) => {
    // the orchestrator's own messages, for the run's first (team_prompt.py); one an extension sent is none
    if (process.env.TEAM_SEAT === "orchestrator" && event.source !== "extension") hook("team_prompt.py", ctx, { prompt: event.text });
  });

  pi.on("tool_call", (event: any, ctx: any) => {
    const said = hook("team_guard.py", ctx, tool(event)).hookSpecificOutput;
    if (said?.permissionDecision === "deny") return { block: true, reason: said.permissionDecisionReason };
  });

  pi.on("tool_result", (event: any, ctx: any) => {
    const said = hook("team_after.py", ctx, { ...tool(event), tool_response: event.content }).hookSpecificOutput;
    const shown = said?.updatedToolOutput ?? event.content; // only messages to hand over: the result as it was
    if (said) return { content: [...shown, { type: "text", text: said.additionalContext }] };
  });

  pi.on("agent_before_settle", (event: any, ctx: any) => {
    const said = hook("team_stop.py", ctx, { stop_hook_active: again });
    if (said.decision !== "block") return;
    again = true;
    const entry = { type: "custom_message", customType: "agent-team", content: said.reason, display: true };
    return { entries: [...event.entries, entry], continue: true };
  });
}
