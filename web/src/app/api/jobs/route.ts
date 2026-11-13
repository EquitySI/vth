import { NextResponse } from "next/server";
import { jobs } from "@/lib/jobs";
import { ValidationError } from "@/lib/args";

export async function GET() {
  const list = jobs.listJobs();
  return NextResponse.json({ ok: true, data: { items: list } });
}

export async function POST(req: Request) {
  try {
    const body = await req.json();
    const { kind, request } = body;

    if (!kind || !request) {
      return NextResponse.json(
        { ok: false, error: { code: "BAD_REQUEST", message: "Job kind and request payload required" } },
        { status: 400 }
      );
    }

    const job = jobs.createJob(kind, request);
    return NextResponse.json({ ok: true, data: job });
  } catch (err: any) {
    if (err instanceof ValidationError) {
      return NextResponse.json(
        { ok: false, error: { code: "VALIDATION_ERROR", message: err.message, details: { field: err.field } } },
        { status: 400 }
      );
    }
    return NextResponse.json(
      { ok: false, error: { code: "JOB_CREATE_FAILED", message: err.message } },
      { status: 400 }
    );
  }
}
