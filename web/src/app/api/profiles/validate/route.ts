import { NextResponse } from "next/server";
import { pbtJson, PbtError } from "@/lib/pbt";
import fs from "fs";
import os from "os";
import path from "path";
import type { VtProfilesValidateV1 } from "@/lib/types.gen";

export async function POST(req: Request) {
  try {
    const body = await req.json();
    const yamlContent = body.yaml;

    if (!yamlContent || typeof yamlContent !== "string") {
      return NextResponse.json(
        { ok: false, error: { code: "BAD_REQUEST", message: "YAML content is required" } },
        { status: 400 }
      );
    }

    if (Buffer.byteLength(yamlContent, "utf8") > 64 * 1024) {
      return NextResponse.json(
        { ok: false, error: { code: "PAYLOAD_TOO_LARGE", message: "YAML size exceeds 64 KB limit" } },
        { status: 400 }
      );
    }

    const tempFile = path.join(os.tmpdir(), `profile_${Date.now()}_${Math.random().toString(16).slice(2)}.yaml`);
    fs.writeFileSync(tempFile, yamlContent, "utf8");

    try {
      const data = await pbtJson<VtProfilesValidateV1["data"]>(["profiles", "validate", tempFile]);
      return NextResponse.json({ ok: true, data });
    } finally {
      if (fs.existsSync(tempFile)) {
        fs.unlinkSync(tempFile);
      }
    }
  } catch (err: any) {
    if (err instanceof PbtError) {
      return NextResponse.json(
        { ok: false, error: { code: err.code, message: err.message, details: err.details } },
        { status: 400 }
      );
    }
    return NextResponse.json(
      { ok: false, error: { code: "INTERNAL", message: err.message } },
      { status: 500 }
    );
  }
}
