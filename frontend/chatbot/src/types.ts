export interface ChatResponse { success: boolean; answer?: string; data: Array<Record<string, unknown>>; mode: "live"; request_id: string; error?: { code: string; message: string }; }
export interface ChatRequest { question: string; model_id: string; session_id: string; }
export interface ChatMessage { role: "assistant" | "user"; content: string; isError?: boolean; }
