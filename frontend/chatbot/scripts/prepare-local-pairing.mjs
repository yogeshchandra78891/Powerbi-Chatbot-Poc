import { randomBytes } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";

const keyFile = new URL("../../../backend/.local-visual-key", import.meta.url);
try {
    writeFileSync(keyFile, randomBytes(32).toString("hex"), { flag: "wx", mode: 0o600 });
} catch (error) {
    if (error.code !== "EEXIST") throw error;
}

const key = readFileSync(keyFile, "utf8").trim();
if (!/^[0-9a-f]{64}$/.test(key)) {
    throw new Error("The local visual key file is invalid.");
}

const output = new URL("../src/localPairing.generated.ts", import.meta.url);
writeFileSync(output, `export const localPairingKey = ${JSON.stringify(key)};\n`, { mode: 0o600 });
