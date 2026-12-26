import { useState } from "react";
import type { Tool } from "./types";

type Skill = Extract<Tool, { kind: "skill" }>;

export async function readSkill(file: File) {
  if (file.size > 320 * 1024) throw new Error("Choose a smaller skill file.");
  const contents = (await file.text()).replace(/\r\n?/g, "\n");
  const parts = /^---[ \t]*\n([\s\S]{1,16384}?)\n---[ \t]*\n([\s\S]*)$/.exec(
    contents,
  );
  if (!parts)
    throw new Error("Choose a SKILL.md with a YAML header and instructions.");
  const { parse } = await import("yaml");
  let data;
  try {
    data = parse(parts[1], { schema: "failsafe", maxAliasCount: 0 });
  } catch {
    throw new Error("Check the YAML in the skill header.");
  }
  if (typeof data?.name !== "string" || typeof data.description !== "string")
    throw new Error("The header needs a name and description.");
  const body = parts[2].replace(/^\n/, "");
  const description = data.description.trim().replace(/\n/g, " ");
  if (
    !body.trim() ||
    body.length > 65536 ||
    description.length > 512 ||
    data.name.length > 48
  )
    throw new Error(
      "Use a name up to 48 characters, a description up to 512 and 1–65,536 characters of instructions.",
    );
  return {
    name: data.name as string,
    description: description as string,
    body,
  };
}

export function SkillFields({ skill }: { skill?: Skill }) {
  const [values, set] = useState({
    name: skill?.name ?? "",
    description: skill?.description ?? "",
    body: skill?.body ?? "",
  });
  const [error, report] = useState("");
  const [loading, load] = useState(false);
  return (
    <>
      <div>
        <label>
          Load SKILL.md
          <input
            type="file"
            aria-describedby="skill-file-note"
            accept=".md,text/markdown"
            disabled={loading}
            onChange={async (event) => {
              const file = event.target.files?.[0];
              if (!file) return;
              report("");
              load(true);
              try {
                set(await readSkill(file));
              } catch (error) {
                report((error as Error).message);
              } finally {
                load(false);
              }
            }}
          />
        </label>
        <small id="skill-file-note">
          Jet copies the name, description and instructions when you save.
          Referenced files and scripts stay on the source host.
        </small>
      </div>
      {error && <span role="alert">{error}</span>}
      <label>
        Name
        <input
          name="name"
          value={values.name}
          placeholder="review"
          maxLength={48}
          required
          onChange={(e) => set({ ...values, name: e.target.value })}
        />
      </label>
      <label>
        Description
        <input
          name="description"
          value={values.description}
          placeholder="When to use this skill"
          maxLength={512}
          required
          onChange={(e) => set({ ...values, description: e.target.value })}
        />
      </label>
      <label>
        Instructions
        <textarea
          name="body"
          value={values.body}
          rows={6}
          maxLength={65536}
          required
          onChange={(e) => set({ ...values, body: e.target.value })}
        />
      </label>
    </>
  );
}
