import { useState } from "react";
import { Send, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import FileUpload from "./FileUpload";

interface ChatInputProps {
  onSubmit: (message: string, files: File[]) => void;
  isLoading: boolean;
  disabled: boolean;
}

const ChatInput = ({ onSubmit, isLoading, disabled }: ChatInputProps) => {
  const [message, setMessage] = useState("");
  const [files, setFiles] = useState<File[]>([]);

  const handleSubmit = () => {
    if ((!message.trim() && files.length === 0) || isLoading || disabled) return;
    onSubmit(message, files);
    setMessage("");
    setFiles([]);
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSubmit();
    }
  };

  return (
    <div className="glass-card p-5 space-y-4">
      <FileUpload files={files} setFiles={setFiles} />

      <div className="flex gap-3">
        <Textarea
          placeholder={disabled ? "Configure API settings first..." : "Type your message..."}
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          onKeyDown={handleKeyDown}
          disabled={disabled || isLoading}
          className="glass-input min-h-[100px] resize-none flex-1"
        />
      </div>

      <div className="flex justify-end">
        <Button
          onClick={handleSubmit}
          disabled={(!message.trim() && files.length === 0) || isLoading || disabled}
          className="glow-button bg-primary hover:bg-primary/90 text-primary-foreground h-11 px-6"
        >
          {isLoading ? (
            <>
              <Loader2 className="w-4 h-4 mr-2 animate-spin" />
              Processing...
            </>
          ) : (
            <>
              <Send className="w-4 h-4 mr-2" />
              Send
            </>
          )}
        </Button>
      </div>
    </div>
  );
};

export default ChatInput;
