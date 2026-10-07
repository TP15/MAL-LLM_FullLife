import { useState } from "react";
import { ChevronDown, ChevronUp, Key, Eye, EyeOff, Check } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

interface ApiKeyConfigProps {
  apiKey: string;
  setApiKey: (key: string) => void;
}

const ApiKeyConfig = ({ apiKey, setApiKey }: ApiKeyConfigProps) => {
  const [isExpanded, setIsExpanded] = useState(!apiKey);
  const [showKey, setShowKey] = useState(false);

  const isConfigured = apiKey.length > 0;

  return (
    <div className="glass-card overflow-hidden fade-in">
      <button
        onClick={() => setIsExpanded(!isExpanded)}
        className="w-full px-5 py-4 flex items-center justify-between hover:bg-surface-hover transition-colors"
      >
        <div className="flex items-center gap-3">
          <div className={`w-8 h-8 rounded-lg flex items-center justify-center ${isConfigured ? 'bg-primary/20' : 'bg-muted'}`}>
            <Key className={`w-4 h-4 ${isConfigured ? 'text-primary' : 'text-muted-foreground'}`} />
          </div>
          <div className="text-left">
            <p className="font-medium text-sm">Gemini API Key</p>
            <p className="text-xs text-muted-foreground">
              {isConfigured ? "Configured" : "Enter your Gemini API key"}
            </p>
          </div>
          {isConfigured && (
            <div className="ml-2 w-5 h-5 rounded-full bg-primary/20 flex items-center justify-center">
              <Check className="w-3 h-3 text-primary" />
            </div>
          )}
        </div>
        {isExpanded ? (
          <ChevronUp className="w-5 h-5 text-muted-foreground" />
        ) : (
          <ChevronDown className="w-5 h-5 text-muted-foreground" />
        )}
      </button>

      {isExpanded && (
        <div className="px-5 pb-5 space-y-4 slide-up">
          <div className="space-y-2">
            <label className="text-sm font-medium text-muted-foreground flex items-center gap-2">
              <Key className="w-4 h-4" />
              Gemini API Key
            </label>
            <div className="relative">
              <Input
                type={showKey ? "text" : "password"}
                placeholder="AIza..."
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                className="glass-input h-11 pr-10"
              />
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="absolute right-1 top-1/2 -translate-y-1/2 h-8 w-8 p-0 hover:bg-surface-hover"
                onClick={() => setShowKey(!showKey)}
              >
                {showKey ? (
                  <EyeOff className="w-4 h-4 text-muted-foreground" />
                ) : (
                  <Eye className="w-4 h-4 text-muted-foreground" />
                )}
              </Button>
            </div>
          </div>

          <p className="text-xs text-muted-foreground">
            Your API key is stored locally in your browser. Get your key at{" "}
            <a 
              href="https://aistudio.google.com/apikey" 
              target="_blank" 
              rel="noopener noreferrer"
              className="text-primary hover:underline"
            >
              Google AI Studio
            </a>
          </p>
        </div>
      )}
    </div>
  );
};

export default ApiKeyConfig;
