import { useState, useEffect } from "react";
import Header from "@/components/Header";
import ApiKeyConfig from "@/components/ApiKeyConfig";
import ChatInput from "@/components/ChatInput";
import ResponseDisplay from "@/components/ResponseDisplay";
import { useToast } from "@/hooks/use-toast";

const Index = () => {
  const { toast } = useToast();
  const [apiKey, setApiKey] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [response, setResponse] = useState<string | null>(null);
  const [outputFile, setOutputFile] = useState<{ name: string; url: string; blob: Blob } | null>(null);

  // Load saved API key from localStorage
  useEffect(() => {
    const savedApiKey = localStorage.getItem("mal-llm-api-key");
    if (savedApiKey) setApiKey(savedApiKey);
  }, []);

  // Save API key to localStorage
  useEffect(() => {
    localStorage.setItem("mal-llm-api-key", apiKey);
  }, [apiKey]);

  const handleSubmit = async (message: string, files: File[]) => {
    if (!apiKey) {
      toast({
        title: "API Key required",
        description: "Please enter your Gemini API key first.",
        variant: "destructive",
      });
      return;
    }

    setIsLoading(true);
    setResponse(null);
    setOutputFile(null);

    try {
      const formData = new FormData();
      formData.append("prompt", message);
      formData.append("api_key", apiKey);
      
      files.forEach((file) => {
        formData.append("files", file);
      });

      const res = await fetch("https://mal-llm-backend-50633719049.europe-west1.run.app/generate-mal", {
        method: "POST",
        body: formData,
      });

      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.detail?.[0]?.msg || `Request failed: ${res.status}`);
      }

      const data = await res.json();

      if (data.status === "success") {
        // Set response with MAL code and compiler status
        const responseText = `**Compiler Status:** ${data.compiler_status}\n\n**MAL Code:**\n\`\`\`\n${data.mal_code}\n\`\`\``;
        setResponse(responseText);

        // Create downloadable MAL file
        const blob = new Blob([data.mal_code], { type: "text/plain" });
        const url = URL.createObjectURL(blob);
        setOutputFile({
          name: "generated.mal",
          url,
          blob,
        });

        toast({
          title: "Success",
          description: data.compiler_status,
        });
      } else {
        throw new Error("Generation failed");
      }
    } catch (error) {
      console.error("Error:", error);
      toast({
        title: "Error",
        description: error instanceof Error ? error.message : "Failed to process request",
        variant: "destructive",
      });
    } finally {
      setIsLoading(false);
    }
  };

  const isConfigured = apiKey.length > 0;

  return (
    <div className="min-h-screen bg-background">
      <Header />
      
      <main className="max-w-3xl mx-auto px-4 py-8 space-y-6">
        <ApiKeyConfig
          apiKey={apiKey}
          setApiKey={setApiKey}
        />

        <ChatInput
          onSubmit={handleSubmit}
          isLoading={isLoading}
          disabled={!isConfigured}
        />

        <ResponseDisplay
          response={response}
          outputFile={outputFile}
        />
      </main>
    </div>
  );
};

export default Index;
