import powerbi from "powerbi-visuals-api";

function contextKey(displayName: string): string {
    const name = displayName.toLowerCase().trim().replace(/^chatbot\s+/, "");
    const explicit = /^context\s*:\s*([a-z0-9_]+)$/.exec(name);
    if (explicit) return explicit[1];
    if (name === "payment context") return "payment_method"; // Compatibility with existing demo measures.
    return name.replace(/\s+context$/, "").replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
}

export function readFilterContext(dataView: powerbi.DataView | undefined): Record<string, string[]> {
    const filters: Record<string, string[]> = {};
    const table = dataView?.table;
    if (!table?.rows?.length || !table.columns) return filters;
    table.columns.forEach((column, index) => {
        const filterName = contextKey(column.displayName || column.queryName || "");
        const value = table.rows![0][index];
        if (!filterName || value === null || value === undefined) return;
        const values = String(value).split("|").map(item => item.trim()).filter(item => item && item !== "__ALL__");
        if (values.length) filters[filterName] = Array.from(new Set(values));
    });
    return filters;
}

export function summariseFilters(filters: Record<string, string[]>): string {
    const values = Object.entries(filters).map(([key, selected]) => `${key.replace(/_/g, " ")}: ${selected.join(", ")}`);
    return values.length ? values.join(" · ") : "No verified filter context assigned";
}
