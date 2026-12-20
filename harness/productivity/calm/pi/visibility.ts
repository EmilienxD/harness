
let active = false;
let stockExportRendering = false;
export type CalmToolCall = {
  rowId: string;
  callId: string;
  summary: string;
  status: "running" | "success" | "error";
  completedAt?: number;
};
let toolCalls: readonly CalmToolCall[] = [];
let toolSpinner = "⠴";

export function getCalmToolSpinner(): string {
  return toolSpinner;
}

export function setCalmToolSpinner(frame: string): void {
  toolSpinner = frame;
}

export function getCalmToolCalls(): readonly CalmToolCall[] {
  return toolCalls;
}

export function setCalmToolCalls(calls: readonly CalmToolCall[]): void {
  toolCalls = calls;
}

export function calmPresentationIsActive(): boolean {
  return active;
}

export function setCalmPresentation(next: boolean): void {
  active = next;
}

export function calmStockExportRenderingIsActive(): boolean {
  return stockExportRendering;
}

export function setCalmStockExportRendering(next: boolean): void {
  stockExportRendering = next;
}

export function calmHidesTranscriptChrome(): boolean {
  return active && !stockExportRendering;
}
