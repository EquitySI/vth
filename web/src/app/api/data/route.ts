import { NextResponse } from "next/server";
import { pbtJson, getProjectRoot } from "@/lib/pbt";
import fs from "fs";
import path from "path";

export async function GET() {
  try {
    const root = getProjectRoot();
    const dataDir = path.join(root, "data");
    const files: string[] = [];

    if (fs.existsSync(dataDir)) {
      const dirEntries = fs.readdirSync(dataDir);
      for (const entry of dirEntries) {
        if (entry.endsWith(".parquet") || entry.endsWith(".csv")) {
          files.push(`data/${entry}`);
        }
      }
    }

    if (files.length === 0) {
      files.push("data/sample_crypto_panel.parquet");
    }

    return NextResponse.json({ ok: true, data: { files } });
  } catch (err: any) {
    return NextResponse.json(
      { ok: false, error: { code: "INTERNAL", message: err.message } },
      { status: 500 }
    );
  }
}
