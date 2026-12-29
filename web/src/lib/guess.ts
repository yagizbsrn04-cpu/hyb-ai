import type { Capability } from "./types";

/** A first guess from the model's name. The user confirms it, because names do not prove abilities. */
export function guessCaps(id: string): Capability[] {
  const s = id.toLowerCase();
  if (/embed|bge|e5-|minilm/.test(s)) return ["embeddings"];
  if (/whisper|transcribe/.test(s)) return ["stt"];
  if (/tts|voice|speech/.test(s)) return ["tts"];
  return /gpt|claude|gemini|vision|llava|-vl|pixtral|gemma/.test(s) ? ["chat", "vision", "tools"] : ["chat", "tools"];
}
