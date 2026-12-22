import { ChatMessage, ChatRequest, ChatResponse } from "./types";
import { localPairingKey } from "./localPairing.generated";

const localBackendOrigin = "http://localhost:8000";

async function withDeadline<T>(
    parent: AbortSignal, milliseconds: number, message: string, request: (signal: AbortSignal) => Promise<T>
): Promise<T> {
    if (parent.aborted) throw new DOMException("Request cancelled", "AbortError");
    const controller = new AbortController();
    const cancel = (): void => controller.abort();
    parent.addEventListener("abort", cancel, { once: true });
    let timedOut = false;
    const timer = setTimeout(() => {
        timedOut = true;
        controller.abort();
    }, milliseconds);
    try {
        return await request(controller.signal);
    } catch (error) {
        if (timedOut && !parent.aborted) throw new Error(message);
        throw error;
    } finally {
        clearTimeout(timer);
        parent.removeEventListener("abort", cancel);
    }
}

function localHistoryUrl(baseUrl: string, sessionId: string): string {
    if (new URL(baseUrl).origin !== localBackendOrigin) {
        throw new Error("Local chat history is available only on localhost.");
    }
    return `${baseUrl.replace(/\/$/, "")}/chat/history/${encodeURIComponent(sessionId)}`;
}

function addLocalPairing(headers: Headers, baseUrl: string): void {
    if (new URL(baseUrl).origin === localBackendOrigin) {
        headers.set("X-Local-Visual-Token", localPairingKey);
    }
}

export async function restoreChat(baseUrl: string, sessionId: string, signal: AbortSignal): Promise<ChatMessage[]> {
    return withDeadline(signal, 8000, "Restoring chat history timed out. Try again.", async requestSignal => {
        const headers = new Headers();
        addLocalPairing(headers, baseUrl);
        const response = await fetch(localHistoryUrl(baseUrl, sessionId), {
            headers,
            redirect: "error",
            signal: requestSignal
        });
        if (response.status === 401) throw new Error("Reimport the visual packaged for this local backend.");
        if (!response.ok) throw new Error("Could not restore local chat history.");
        const payload = await response.json();
        if (!Array.isArray(payload.messages)) throw new Error("The backend returned invalid chat history.");
        return payload.messages as ChatMessage[];
    });
}

export async function clearChat(baseUrl: string, sessionId: string, signal: AbortSignal): Promise<void> {
    return withDeadline(signal, 8000, "Clearing chat timed out. Try again.", async requestSignal => {
        const headers = new Headers();
        addLocalPairing(headers, baseUrl);
        const response = await fetch(`${localHistoryUrl(baseUrl, sessionId)}/clear`, {
            method: "POST",
            headers,
            redirect: "error",
            signal: requestSignal
        });
        if (!response.ok) throw new Error("Could not clear the saved chat.");
    });
}

export async function sendChatRequest(
    baseUrl: string, request: ChatRequest, signal: AbortSignal, localAuthRequired: boolean,
): Promise<ChatResponse> {
    const headers = new Headers({ "Content-Type": "application/json" });
    if (localAuthRequired) addLocalPairing(headers, baseUrl);
    // A cold request can read the schema, generate DAX, run it, and format the result.
    return withDeadline(signal, 125000, "The chat request timed out. Try again.", async requestSignal => {
        const response = await fetch(`${baseUrl.replace(/\/$/, "")}/chat`, {
            method: "POST",
            headers,
            body: JSON.stringify(request),
            redirect: "error",
            signal: requestSignal
        });
        const payload = await response.json().catch(() => null);
        if (!response.ok || !payload || payload.success !== true || payload.mode !== "live" || typeof payload.answer !== "string") {
            throw new Error(payload?.detail?.error?.message || payload?.error?.message || "The chatbot service returned an invalid response.");
        }
        return payload as ChatResponse;
    });
}

export async function checkHealth(
    baseUrl: string, signal: AbortSignal,
): Promise<{ localAuthRequired: boolean }> {
    return withDeadline(signal, 5000, "Backend connection timed out.", async requestSignal => {
        const response = await fetch(`${baseUrl.replace(/\/$/, "")}/health`, { redirect: "error", signal: requestSignal });
        const payload = await response.json().catch(() => null);
        if (!response.ok || payload?.status !== "ok" || payload.mode !== "live") throw new Error("Live backend unavailable");
        return {
            localAuthRequired: payload.local_visual_auth_required === true && new URL(baseUrl).origin === localBackendOrigin,
        };
    });
}
