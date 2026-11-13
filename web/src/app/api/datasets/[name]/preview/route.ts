import { NextResponse } from "next/server";
import { pbtJson, PbtError } from "@/lib/pbt";
import { validateDatasetName } from "@/lib/args";
import type { VtDataPreviewV1 } from "@/lib/types.gen";

export async function GET(
  req: Request,
  { params }: { params: Promise<{ name: string }> }
) {
  try {
    const { name } = await params;
    const cleanName = validateDatasetName(name);

    const { searchParams } = new URL(req.url);
    const limit = searchParams.get("limit") || "100";
    const offset = searchParams.get("offset") || "0";

    const args = ["data", "preview", cleanName, "--limit", limit, "--offset", offset];
    const data = await pbtJson<VtDataPreviewV1["data"]>(args);
    return NextResponse.json({ ok: true, data });
  } catch (err: any) {
    if (err instanceof PbtError) {
      return NextResponse.json(
        { ok: false, error: { code: err.code, message: err.message, details: err.details } },
        { status: 400 }
      );
    }
    return NextResponse.json(
      { ok: false, error: { code: "INTERNAL", message: err.message } },
      { status: 400 }
    );
  }
}
