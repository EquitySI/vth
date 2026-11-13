import { NextResponse } from "next/server";
import { pbtJson, PbtError } from "@/lib/pbt";
import { validateIdentifier } from "@/lib/args";
import type { VtRunsShowV1, VtRunsDeleteV1 } from "@/lib/types.gen";

export async function GET(
  req: Request,
  { params }: { params: Promise<{ id: string }> }
) {
  try {
    const { id } = await params;
    const cleanId = validateIdentifier(id, "run_id");

    const { searchParams } = new URL(req.url);
    const page = searchParams.get("page");
    const pageSize = searchParams.get("pageSize") || searchParams.get("page_size");
    const withCurve = searchParams.get("withCurve") !== "false";

    const args = ["runs", "show", cleanId];
    if (page) args.push("--page", page);
    if (pageSize) args.push("--page-size", pageSize);
    if (withCurve) args.push("--with-curve");

    const data = await pbtJson<VtRunsShowV1["data"]>(args);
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

export async function DELETE(
  req: Request,
  { params }: { params: Promise<{ id: string }> }
) {
  try {
    const { id } = await params;
    const cleanId = validateIdentifier(id, "run_id");

    const data = await pbtJson<VtRunsDeleteV1["data"]>(["runs", "delete", cleanId, "--yes"]);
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
