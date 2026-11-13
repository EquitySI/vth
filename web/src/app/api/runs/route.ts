import { NextResponse } from "next/server";
import { pbtJson, PbtError } from "@/lib/pbt";
import type { VtRunsListV1 } from "@/lib/types.gen";

export async function GET(req: Request) {
  try {
    const { searchParams } = new URL(req.url);
    const args = ["runs", "list"];

    const page = searchParams.get("page");
    const pageSize = searchParams.get("pageSize") || searchParams.get("page_size");
    const alpha = searchParams.get("alpha");
    const profile = searchParams.get("profile");
    const kind = searchParams.get("kind");
    const since = searchParams.get("since");

    if (page) args.push("--page", page);
    if (pageSize) args.push("--page-size", pageSize);
    if (alpha) args.push("--alpha", alpha);
    if (profile) args.push("--profile", profile);
    if (kind) args.push("--kind", kind);
    if (since) args.push("--since", since);

    const data = await pbtJson<VtRunsListV1["data"]>(args);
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
