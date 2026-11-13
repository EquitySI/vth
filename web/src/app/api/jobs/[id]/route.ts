import { NextResponse } from "next/server";
import { jobs } from "@/lib/jobs";

export async function GET(
  req: Request,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params;
  const job = jobs.getJob(id);

  if (!job) {
    return NextResponse.json(
      { ok: false, error: { code: "NOT_FOUND", message: `Job '${id}' not found` } },
      { status: 404 }
    );
  }

  return NextResponse.json({ ok: true, data: job });
}

export async function DELETE(
  req: Request,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params;
  const cancelled = jobs.cancelJob(id);

  if (!cancelled) {
    return NextResponse.json(
      { ok: false, error: { code: "CANCEL_FAILED", message: `Job '${id}' could not be cancelled or not found` } },
      { status: 400 }
    );
  }

  return NextResponse.json({ ok: true, data: { id, cancelled: true } });
}
