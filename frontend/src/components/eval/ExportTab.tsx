import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { Button } from "@/components/ui/button";
import { evalApi } from "@/lib/api";
import { SimpleTable } from "@/components/eval/shared";

// ---- export (FR-28) ----------------------------------------------------------------------------------------

export function ExportTab({ id }: { id: string }) {
  const status = useQuery({ queryKey: ["eval", "status", id], queryFn: () => evalApi.status(id) });
  const m = status.data?.manifest;
  return (
    <div className="space-y-3 text-sm">
      <p>The archive holds the manifest, all LCO exports, the recorded model answers, the judge answers, every score record and one CSV per scorer.</p>
      <Button asChild>
        <a href={evalApi.exportUrl(id)} download={`${id}.zip`}><Download className="mr-1 h-4 w-4" /> Download {id}.zip</a>
      </Button>
      {m && (
        <SimpleTable
          columns={["Manifest", "Value"]}
          rows={[["hash", m.hash], ["commit", m.commit ?? "unknown"], ["generator models", JSON.stringify(m.generator_models)], ["judge models", JSON.stringify(m.judge_models)]]}
        />
      )}
    </div>
  );
}
