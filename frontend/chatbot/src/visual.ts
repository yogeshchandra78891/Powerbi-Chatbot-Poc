"use strict";

import powerbi from "powerbi-visuals-api";
import { FormattingSettingsService } from "powerbi-visuals-utils-formattingmodel";
import "./../style/visual.less";
import { checkHealth, clearChat, restoreChat, sendChatRequest } from "./api";
import { readFilterContext, summariseFilters } from "./filterContext";
import { ChatMessage } from "./types";
import { VisualFormattingSettingsModel } from "./settings";

import VisualConstructorOptions = powerbi.extensibility.visual.VisualConstructorOptions;
import VisualUpdateOptions = powerbi.extensibility.visual.VisualUpdateOptions;
import IVisual = powerbi.extensibility.visual.IVisual;
import IVisualEventService = powerbi.extensibility.IVisualEventService;

export class Visual implements IVisual {
    private readonly events: IVisualEventService;
    private readonly target: HTMLElement;
    private readonly formattingSettingsService = new FormattingSettingsService();
    private formattingSettings = new VisualFormattingSettingsModel();
    private readonly sessionId = this.createSessionId();
    private messages: ChatMessage[] = [];
    private filters: Record<string, string[]> = {};
    private activeRequest?: AbortController;
    private healthRequest?: AbortController;
    private historyRequest?: AbortController;
    private localHistoryEnabled = false;
    private historyRestored = false;
    private checkedBackendUrl?: string;
    private root!: HTMLElement; private titleNode!: HTMLElement; private statusNode!: HTMLElement; private filterNode!: HTMLElement;
    private conversationNode!: HTMLElement; private input!: HTMLTextAreaElement; private sendButton!: HTMLButtonElement; private clearButton!: HTMLButtonElement;

    constructor(options: VisualConstructorOptions) {
        this.events = options.host.eventService;
        this.target = options.element;
        this.buildInterface();
        this.resetConversation();
    }

    public update(options: VisualUpdateOptions): void {
        this.events.renderingStarted(options);
        try {
            const dataView = options.dataViews?.[0];
            this.formattingSettings = this.formattingSettingsService.populateFormattingSettingsModel(VisualFormattingSettingsModel, dataView);
            this.filters = readFilterContext(dataView);
            this.applySettings();
            this.root.style.width = `${Math.max(0, options.viewport.width)}px`;
            this.root.style.height = `${Math.max(0, options.viewport.height)}px`;
            if (this.checkedBackendUrl !== this.backendUrl()) void this.checkConnection();
            this.events.renderingFinished(options);
        } catch (error) { this.events.renderingFailed(options, String(error)); }
    }

    public destroy(): void { this.activeRequest?.abort(); this.healthRequest?.abort(); this.historyRequest?.abort(); }
    public getFormattingModel(): powerbi.visuals.FormattingModel { return this.formattingSettingsService.buildFormattingModel(this.formattingSettings); }

    private buildInterface(): void {
        this.target.replaceChildren(); this.root = document.createElement("section"); this.root.className = "chatbot";
        const header = document.createElement("header"); header.className = "chatbot__header";
        const heading = document.createElement("div"); heading.className = "chatbot__heading";
        const icon = document.createElement("span"); icon.className = "chatbot__icon"; icon.textContent = "✦";
        this.titleNode = document.createElement("h2"); heading.append(icon, this.titleNode);
        this.statusNode = document.createElement("span"); this.statusNode.className = "chatbot__status chatbot__status--checking"; this.statusNode.textContent = "Checking"; header.append(heading, this.statusNode);
        this.filterNode = document.createElement("div"); this.filterNode.className = "chatbot__filters";
        this.conversationNode = document.createElement("main"); this.conversationNode.className = "chatbot__conversation"; this.conversationNode.setAttribute("aria-live", "polite");
        this.conversationNode.tabIndex = 0;
        this.conversationNode.setAttribute("aria-label", "Chat messages");
        this.conversationNode.addEventListener("keydown", event => this.handleConversationShortcut(event));
        this.conversationNode.addEventListener("copy", event => event.stopPropagation());
        const composer = document.createElement("div"); composer.className = "chatbot__composer";
        this.input = document.createElement("textarea"); this.input.className = "chatbot__input"; this.input.rows = 2; this.input.placeholder = "Ask about your data..."; this.input.setAttribute("aria-label", "Question for the Power BI assistant");
        this.input.addEventListener("keydown", event => {
            if ((event.ctrlKey || event.metaKey) && /^[acvx]$/i.test(event.key)) {
                event.stopPropagation();
            } else if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
                event.preventDefault();
                void this.sendMessage();
            }
        });
        for (const clipboardEvent of ["copy", "cut", "paste"]) {
            this.input.addEventListener(clipboardEvent, event => event.stopPropagation());
        }
        const actions = document.createElement("div"); actions.className = "chatbot__actions";
        this.clearButton = document.createElement("button"); this.clearButton.className = "chatbot__clear"; this.clearButton.type = "button"; this.clearButton.textContent = "Clear"; this.clearButton.addEventListener("click", () => void this.clearConversation());
        this.sendButton = document.createElement("button"); this.sendButton.className = "chatbot__send"; this.sendButton.type = "button"; this.sendButton.textContent = "Send"; this.sendButton.addEventListener("click", () => void this.sendMessage());
        actions.append(this.clearButton, this.sendButton); composer.append(this.input, actions); this.root.append(header, this.filterNode, this.conversationNode, composer); this.target.append(this.root);
    }

    private handleConversationShortcut(event: KeyboardEvent): void {
        if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
        const key = event.key.toLowerCase();
        if (key === "c") {
            event.stopPropagation();
        } else if (key === "a") {
            const selection = document.getSelection();
            if (!selection) return;
            event.preventDefault();
            event.stopPropagation();
            const target = event.target instanceof Element ? event.target : this.conversationNode;
            const range = document.createRange();
            range.selectNodeContents(target.closest(".chatbot__message") ?? this.conversationNode);
            selection.removeAllRanges();
            selection.addRange(range);
        }
    }

    private applySettings(): void {
        const card = this.formattingSettings.chatSettingsCard;
        this.titleNode.textContent = card.chatbotTitle.value || "Power BI Assistant";
        this.filterNode.textContent = `Active filters: ${summariseFilters(this.filters)}`; this.filterNode.hidden = !card.showFilters.value;
        const welcome = card.welcomeMessage.value || "Hello! Ask me about your data.";
        if (this.messages[0]?.content !== welcome) {
            this.messages[0] = { role: "assistant", content: welcome };
            this.renderMessages();
        }
    }
    private resetConversation(): void { this.messages = [{ role: "assistant", content: this.formattingSettings.chatSettingsCard.welcomeMessage.value || "Hello! Ask me about your data." }]; this.renderMessages(); }
    private renderMessages(): void {
        if (!this.conversationNode) return; this.conversationNode.replaceChildren();
        this.messages.forEach(message => {
            const bubble = document.createElement("div");
            bubble.className = `chatbot__message chatbot__message--${message.role}${message.isError ? " chatbot__message--error" : ""}`;
            bubble.textContent = message.content;
            bubble.tabIndex = 0;
            this.conversationNode.append(bubble);
        });
        this.conversationNode.scrollTop = this.conversationNode.scrollHeight;
    }
    private async checkConnection(): Promise<void> {
        const url = this.backendUrl();
        if (url !== this.checkedBackendUrl) {
            this.historyRequest?.abort();
            this.historyRequest = undefined;
            this.localHistoryEnabled = false;
            this.historyRestored = false;
            this.resetConversation();
        }
        this.checkedBackendUrl = url;
        this.healthRequest?.abort();
        const controller = new AbortController();
        this.healthRequest = controller;
        this.updateBusyState();
        this.statusNode.className = "chatbot__status chatbot__status--checking"; this.statusNode.textContent = "Checking";
        try {
            const health = await checkHealth(url, controller.signal);
            if (controller.signal.aborted) return;
            this.localHistoryEnabled = health.localAuthRequired;
            this.statusNode.className = "chatbot__status chatbot__status--connected";
            this.statusNode.textContent = `${health.mode} connected`;
            if (this.localHistoryEnabled) await this.restoreHistory(url);
        }
        catch (error) {
            if ((error as Error).name !== "AbortError") {
                this.statusNode.className = "chatbot__status chatbot__status--offline";
                this.statusNode.textContent = "Backend offline";
            }
        } finally {
            if (this.healthRequest === controller) this.healthRequest = undefined;
            this.updateBusyState();
        }
    }
    private async restoreHistory(url: string): Promise<boolean> {
        if (this.historyRestored) return true;
        if (this.historyRequest || this.activeRequest) return false;
        const controller = new AbortController();
        this.historyRequest = controller;
        this.updateBusyState();
        try {
            const messages = await restoreChat(url, this.sessionId, controller.signal);
            if (controller.signal.aborted) return false;
            this.historyRestored = true;
            this.messages = [this.messages[0], ...messages];
            this.renderMessages();
            return true;
        } catch (error) {
            if (!controller.signal.aborted) {
                this.messages.push({ role: "assistant", content: (error as Error).message, isError: true });
                this.renderMessages();
            }
            return false;
        } finally {
            if (this.historyRequest === controller) this.historyRequest = undefined;
            this.updateBusyState();
        }
    }
    private async clearConversation(): Promise<void> {
        if (this.healthRequest || this.historyRequest || this.activeRequest) return;
        if (!this.localHistoryEnabled) {
            this.resetConversation();
            return;
        }
        const controller = new AbortController();
        this.historyRequest = controller;
        this.updateBusyState();
        try {
            await clearChat(this.backendUrl(), this.sessionId, controller.signal);
            if (!controller.signal.aborted) this.resetConversation();
        } catch (error) {
            if (!controller.signal.aborted) {
                this.messages.push({ role: "assistant", content: (error as Error).message, isError: true });
                this.renderMessages();
            }
        } finally {
            if (this.historyRequest === controller) this.historyRequest = undefined;
            this.updateBusyState();
        }
    }
    private async sendMessage(): Promise<void> {
        const question = this.input.value.trim();
        if (!question || this.activeRequest || this.historyRequest || this.healthRequest) return;
        const url = this.backendUrl();
        if (this.checkedBackendUrl !== url || this.statusNode.textContent === "Backend offline") await this.checkConnection();
        if (this.localHistoryEnabled && !await this.restoreHistory(url)) return;
        if (this.activeRequest || this.historyRequest) return;
        this.messages.push({ role: "user", content: question });
        this.input.value = "";
        this.renderMessages();
        this.activeRequest = new AbortController();
        this.updateBusyState();
        try { const response = await sendChatRequest(url, { question, model_id: this.formattingSettings.chatSettingsCard.modelAlias.value || "sales", session_id: this.sessionId, filters: this.filters }, this.activeRequest.signal, this.localHistoryEnabled); this.messages.push({ role: "assistant", content: response.answer || "No answer was returned." }); }
        catch (error) { if ((error as Error).name !== "AbortError") this.messages.push({ role: "assistant", content: (error as Error).message || "Unable to reach the chatbot backend.", isError: true }); }
        finally { this.activeRequest = undefined; this.updateBusyState(); this.renderMessages(); }
    }
    private updateBusyState(): void {
        const busy = Boolean(this.activeRequest || this.healthRequest || this.historyRequest);
        this.sendButton.disabled = busy;
        this.clearButton.disabled = busy;
        this.input.readOnly = this.activeRequest !== undefined;
        this.sendButton.textContent = this.activeRequest ? "Working…" : "Send";
    }
    private backendUrl(): string { return this.formattingSettings.chatSettingsCard.backendUrl.value || "http://localhost:8000"; }
    private createSessionId(): string {
        const bytes = new Uint8Array(16);
        window.crypto.getRandomValues(bytes);
        return `pbi-chat-${Array.from(bytes, value => value.toString(16).padStart(2, "0")).join("")}`;
    }
}
