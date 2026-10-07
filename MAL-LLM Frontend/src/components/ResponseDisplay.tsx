import { Download, FileOutput, MessageSquare, Copy, Check } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useState } from "react";

interface ResponseDisplayProps {
  response: string | null;
  outputFile: { name: string; url: string; blob: Blob } | null;
}

const ResponseDisplay = ({ response, outputFile }: ResponseDisplayProps) => {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    if (response) {
      await navigator.clipboard.writeText(response);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  const handleDownload = () => {
    if (outputFile) {
      const link = document.createElement("a");
      link.href = outputFile.url;
      link.download = outputFile.name;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
    }
  };

  if (!response && !outputFile) {
    return (
      <div className="glass-card p-8 text-center">
        <div className="w-16 h-16 rounded-2xl bg-muted mx-auto flex items-center justify-center mb-4">
          <MessageSquare className="w-8 h-8 text-muted-foreground" />
        </div>
        <p className="text-muted-foreground">
          Your response will appear here
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-4 slide-up">
      {response && (
        <div className="glass-card overflow-hidden">
          <div className="px-5 py-3 border-b border-border/50 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <MessageSquare className="w-4 h-4 text-primary" />
              <span className="text-sm font-medium">Response</span>
            </div>
            <Button
              variant="ghost"
              size="sm"
              onClick={handleCopy}
              className="h-8 px-3 hover:bg-surface-hover"
            >
              {copied ? (
                <>
                  <Check className="w-4 h-4 mr-2 text-primary" />
                  Copied
                </>
              ) : (
                <>
                  <Copy className="w-4 h-4 mr-2" />
                  Copy
                </>
              )}
            </Button>
          </div>
          <div className="p-5">
            <p className="text-sm leading-relaxed whitespace-pre-wrap">{response}</p>
          </div>
        </div>
      )}

      {outputFile && (
        <div className="glass-card p-5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-lg bg-primary/20 flex items-center justify-center">
                <FileOutput className="w-5 h-5 text-primary" />
              </div>
              <div>
                <p className="font-medium text-sm">{outputFile.name}</p>
                <p className="text-xs text-muted-foreground">Ready for download</p>
              </div>
            </div>
            <Button
              onClick={handleDownload}
              className="glow-button bg-primary hover:bg-primary/90 text-primary-foreground"
            >
              <Download className="w-4 h-4 mr-2" />
              Download
            </Button>
          </div>
        </div>
      )}
    </div>
  );
};

export default ResponseDisplay;
