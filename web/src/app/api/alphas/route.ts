import { NextResponse } from "next/server";
import { pbtJson, PbtError } from "@/lib/pbt";
import type { VtAlphasListV1 } from "@/lib/types.gen";

export async function GET() {
  try {
    const data = await pbtJson<VtAlphasListV1["data"]>(["alphas", "list"]);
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
