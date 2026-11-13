import { NextResponse } from "next/server";
import { pbtJson, PbtError } from "@/lib/pbt";
import type { VtDataListV1 } from "@/lib/types.gen";

export async function GET() {
  try {
    const data = await pbtJson<VtDataListV1["data"]>(["data", "list"]);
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
