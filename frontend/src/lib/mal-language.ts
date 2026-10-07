// Minimal syntax highlighting for .mal sources (CodeMirror stream language).
import { StreamLanguage, type StreamParser } from "@codemirror/language";

const KEYWORDS = new Set(["category", "asset", "abstract", "extends", "associations", "let", "include", "info", "user", "developer", "modeler"]);

const parser: StreamParser<{ inString: boolean }> = {
  startState: () => ({ inString: false }),
  token(stream, state) {
    if (state.inString) {
      while (!stream.eol()) {
        if (stream.next() === '"') {
          state.inString = false;
          break;
        }
      }
      return "string";
    }
    if (stream.eatSpace()) return null;
    if (stream.match("//")) {
      stream.skipToEnd();
      return "comment";
    }
    if (stream.match(/^#(id|version)/)) return "meta";
    if (stream.peek() === '"') {
      stream.next();
      state.inString = true;
      return "string";
    }
    if (stream.match(/^(->|\+>|<-|-->|<--|\\\/|\/\\)/)) return "operator";
    if (stream.match(/^[|&#]/)) return "keyword";
    if (stream.match(/^!?E\b/)) return "keyword";
    if (stream.match(/^@\w+/)) return "annotation";
    if (stream.match(/^\[[^\]]*\]/)) return "typeName";
    if (stream.match(/^\d+(\.\d+)?/)) return "number";
    const word = stream.match(/^[A-Za-z_]\w*/) as RegExpMatchArray | null;
    if (word) return KEYWORDS.has(word[0]) ? "keyword" : /^[A-Z]/.test(word[0]) ? "className" : "variableName";
    stream.next();
    return null;
  },
};

export const malLanguage = StreamLanguage.define(parser);
