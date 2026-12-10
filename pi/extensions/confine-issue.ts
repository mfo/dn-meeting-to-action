// Confines the issue drafter: it may read its request, its skill and its own draft,
// and write that one draft. No other tool, no other path.
import { realpathSync } from "node:fs";
import { basename, dirname, resolve, sep } from "node:path";

function real(path: string): string {
  try {
    return realpathSync(path);
  } catch {
    // a file about to be created: resolve its parent instead
    return resolve(realpathSync(dirname(path)), basename(path));
  }
}

export default function (pi: any) {
  const request = real(process.env.MEETING_ISSUE_REQUEST!);
  const draft = real(process.env.MEETING_ISSUE_DRAFT!);
  const skillDir = real(process.env.MEETING_SKILL_DIR!);

  pi.on("tool_call", async (event: any, ctx: any) => {
    const block = (reason: string) => ({ block: true, reason });
    if (event.toolName !== "read" && event.toolName !== "write") {
      return block(`Tool ${event.toolName} is not allowed here.`);
    }

    let target: string;
    try {
      target = real(resolve(ctx.cwd, String(event.input.path)));
    } catch {
      return block("Path does not resolve.");
    }

    if (event.toolName === "write") {
      return target === draft ? undefined : block("The only file to write is the draft.");
    }
    if (target === request || target === draft || target.startsWith(skillDir + sep)) return;
    return block("Reads are limited to the request, the draft and the skill.");
  });
}
