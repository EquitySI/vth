import { NextResponse } from "next/server";
import { pbtJson, PbtError } from "@/lib/pbt";
import { validateDatasetName } from "@/lib/args";
import type { VtDataShowV1 } from "@/lib/types.gen";

export async function GET(
  req: Request,
  { params }: { params: Promise<{ name: string }> }
) {
  try {
    const { name } = await params;
    const cleanName = validateDatasetName(name);
    const data = await pbtJson<VtDataShowV1["data"]>(["data", "show", cleanName]);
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
