import { useEffect, useState } from "react";
import { Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { notifyError } from "@/hooks/useAction";
import { api } from "@/lib/api";
import type { Project } from "@/lib/types";

export function ProjectDialog({ open, project, onClose, onSaved }: { open: boolean; project: Project | null; onClose: () => void; onSaved: (p: Project) => void }) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (open) {
      setName(project?.name ?? "");
      setDescription(project?.description ?? "");
    }
  }, [open, project]);
  const save = async () => {
    setBusy(true);
    try {
      const saved = project ? await api.updateProject(project.project_id, name.trim(), description) : await api.createProject(name.trim(), description);
      toast.success(project ? "Project saved" : "Project created");
      onSaved(saved);
    } catch (error) {
      notifyError(error);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>{project ? "Edit project" : "New project"}</DialogTitle>
          <DialogDescription>A project groups the runs of one modelling task and all branches created from them.</DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1">
            <Label htmlFor="project-name">Name</Label>
            <Input id="project-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Hospital ransomware study" className="glass-input" />
          </div>
          <div className="space-y-1">
            <Label htmlFor="project-description">Description (optional)</Label>
            <Textarea id="project-description" value={description} onChange={(e) => setDescription(e.target.value)} rows={4} placeholder="Goal, scope, sources…" className="glass-input" />
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button onClick={save} disabled={busy || !name.trim()}>{busy ? "Saving…" : project ? "Save" : "Create project"}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function DeleteProjectButton({ project, onDeleted }: { project: Project; onDeleted: () => void }) {
  const [open, setOpen] = useState(false);
  const remove = async () => {
    try {
      await api.deleteProject(project.project_id);
      toast.success("Project deleted");
      setOpen(false);
      onDeleted();
    } catch (error) {
      notifyError(error);
    }
  };
  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)} disabled={project.run_count > 0} title={project.run_count > 0 ? "Move or remove its runs first" : "Delete the empty project"}>
        <Trash2 className="mr-2 h-4 w-4" /> Delete
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>Delete project “{project.name}”?</DialogTitle>
            <DialogDescription>The project is empty; deleting it removes only the project itself.</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
            <Button variant="destructive" onClick={remove}>Delete</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
