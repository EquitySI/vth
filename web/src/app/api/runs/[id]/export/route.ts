import { NextResponse } from "next/server";
import { pbtJson, PbtError } from "@/lib/pbt";
import { validateIdentifier } from "@/lib/args";
import type { VtRunsExportV1 } from "@/lib/types.gen";

export async function GET(
  req: Request,
  { params }: { params: Promise<{ id: string }> }
) {
  try {
    const { id } = await params;
    const cleanId = validateIdentifier(id, "run_id");

    const { searchParams } = new URL(req.url);
    const what = searchParams.get("what") || "equity";
    const format = searchParams.get("format") || "json";
    const step = searchParams.get("step") || "1";
    const variant = searchParams.get("variant") || "main";

    const args = [
      "runs",
      "export",
      cleanId,
      "--what",
      what,
      "--format",
      format,
      "--step",
      step,
      "--variant",
      variant,
    ];

    const data = await pbtJson<VtRunsExportV1["data"]>(args);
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
      { status: 500 }
    );
  }
}
