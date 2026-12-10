// Confines the notes agent: it may read the meeting folder and its skill, and write
// only notes.md and actions.md. Anything else is blocked, unknown tools included.
import { realpathSync } from "node:fs";
import { basename, dirname, resolve, sep } from "node:path";

const WRITABLE = ["notes.md", "actions.md"];

function real(path: string): string {
  try {
    return realpathSync(path);
  } catch {
    // a file about to be created: resolve its parent instead
    return resolve(realpathSync(dirname(path)), basename(path));
  }
}

function inside(path: string, dir: string): boolean {
  return path === dir || path.startsWith(dir + sep);
}

export default function (pi: any) {
  const meetingDir = real(process.env.MEETING_DIR!);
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
      return block("Path does not resolve inside the meeting folder.");
    }

    if (event.toolName === "read") {
      if (inside(target, meetingDir) || inside(target, skillDir)) return;
      return block("Reads are limited to the meeting folder.");
    }
    if (dirname(target) === meetingDir && WRITABLE.includes(basename(target))) return;
    return block(`Writes are limited to ${WRITABLE.join(" and ")} in the meeting folder.`);
  });
}
