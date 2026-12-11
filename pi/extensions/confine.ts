// Confines the notes agent: it may read the meeting folder, its skill and the glossary, write notes.md,
// actions.md and drafts under propositions/, and run `gh issue create` once the user confirms.
// Anything else is blocked, unknown tools included.
import { realpathSync } from "node:fs";
import { basename, dirname, resolve, sep } from "node:path";

const WRITABLE = ["notes.md", "actions.md"];
const DRAFTS = "propositions";
// exactly the command the skill gives: a repository, a quoted title, and a draft of propositions/ as body.
// No other flag, so no other local file can be sent, and no pipe, substitution or second command.
const ISSUE_COMMAND = /^gh issue create --repo [\w.-]+\/[\w.-]+ --title "[^"$`\\\n]*" --body-file propositions\/[\w-]+\.md$/;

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
  const glossary = process.env.MEETING_GLOSSARY ? real(process.env.MEETING_GLOSSARY) : "";

  pi.on("tool_call", async (event: any, ctx: any) => {
    const block = (reason: string) => ({ block: true, reason });
    if (event.toolName === "bash") {
      const command = String(event.input.command).trim();
      if (!ISSUE_COMMAND.test(command)) return block("The only command allowed is: gh issue create --repo owner/name --title \"...\" --body-file propositions/<name>.md");
      if (!ctx.hasUI) return block("Nobody is here to confirm: leave the draft in propositions/.");
      if (await ctx.ui.confirm("Créer cette issue GitHub ?", command)) return;
      return block("The user declined. Keep the draft and ask what to change.");
    }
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
      if (inside(target, meetingDir) || inside(target, skillDir) || target === glossary) return;
      return block("Reads are limited to the meeting folder.");
    }
    if (dirname(target) === meetingDir && WRITABLE.includes(basename(target))) return;
    if (dirname(target) === resolve(meetingDir, DRAFTS) && target.endsWith(".md")) return;
    return block(`Writes are limited to ${WRITABLE.join(", ")} and ${DRAFTS}/*.md in the meeting folder.`);
  });
}
