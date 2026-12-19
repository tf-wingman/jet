export type Attachment = { filename: string; hash: string };

export type WorkSummary = {
  request_id: string;
  files_changed: number;
  file_operations: number;
  commands: number;
  failed: number;
  omitted: number;
  current: string | null;
  paths?: string[];
};

export type WorkReport = {
  request_id: string;
  items: {
    id: string;
    kind: "files" | "command";
    state: string;
    files: { path: string; change: string | null; diff: string | null }[];
    omitted_files: number;
    command: string | null;
    exit_code: number | null;
    output: string | null;
  }[];
};

export function words(value: string) {
  return value
    .replaceAll("_", " ")
    .replace(/^./, (initial) => initial.toUpperCase());
}
