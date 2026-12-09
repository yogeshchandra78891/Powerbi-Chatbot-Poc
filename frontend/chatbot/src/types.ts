export interface ChatResponse { success: boolean; answer?: string; data: Array<Record<string, unknown>>; applied_filters: Record<string, string[]>; mode: "mock" | "live"; request_id: string; error?: { code: string; message: string }; }
export interface ChatRequest { question: string; model_id: string; session_id: string; filters: Record<string, string[]>; }
export interface ChatMessage { role: "assistant" | "user"; content: string; isError?: boolean; }
