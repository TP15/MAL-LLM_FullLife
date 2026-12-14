// Documentation page (D-065): grouping of the document list and links between documents.
import type { DocEntry } from "./types";

export interface DocGroup {
  label: string;
  items: { path: string; label: string; hint: string | null }[];
}

const FOLDER_LABEL: Record<string, string> = { docs: "Documentation", "docs/notes": "Notes", "docs/plan": "Plan and specs" };

function folderOf(path: string): string {
  const i = path.lastIndexOf("/");
  return i < 0 ? "" : path.slice(0, i);
}

/** READMEs (named by their folder) first, then docs/ by folder; ``filter`` matches path and title. */
export function docGroups(entries: DocEntry[], filter = ""): DocGroup[] {
  const q = filter.trim().toLowerCase();
  const shown = entries.filter((e) => !q || `${e.path} ${e.title}`.toLowerCase().includes(q));
  const groups: DocGroup[] = [];
  const readmes = shown.filter((e) => e.group === "README");
  if (readmes.length)
    groups.push({ label: "READMEs", items: readmes.map((e) => ({ path: e.path, label: folderOf(e.path) || "Repository", hint: e.title })) });
  const byFolder = new Map<string, DocEntry[]>();
  shown
    .filter((e) => e.group !== "README")
    .forEach((e) => byFolder.set(folderOf(e.path), [...(byFolder.get(folderOf(e.path)) ?? []), e]));
  byFolder.forEach((items, folder) =>
    groups.push({ label: FOLDER_LABEL[folder] ?? folder, items: items.map((e) => ({ path: e.path, label: e.title, hint: e.path.slice(folder.length + 1) })) }),
  );
  return groups;
}

/** In-app route for a relative link of document ``from`` if it points to a listed document, else null. */
export function resolveDocLink(from: string, href: string, known: Set<string>): string | null {
  const target = href.split("#")[0];
  if (!target) return null;
  const parts = target.startsWith("/") ? [] : folderOf(from).split("/").filter(Boolean);
  for (const part of target.split("/")) {
    if (!part || part === ".") continue;
    if (part === "..") parts.pop();
    else parts.push(decodeURIComponent(part));
  }
  const path = parts.join("/");
  return known.has(path) ? `/docs?path=${encodeURIComponent(path)}` : null;
}
