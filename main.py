import os
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from supabase import Client, create_client

app = FastAPI(title="Crop Diagnostics API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip()
SUPABASE_KEY = (
    os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    or os.environ.get("SUPABASE_KEY")
    or ""
).strip()
SUPABASE_BUCKET = os.environ.get("SUPABASE_BUCKET", "crop-images").strip()
REPORTS_TABLE = "farm_reports"


def get_supabase() -> Client:
    if not SUPABASE_URL or not SUPABASE_KEY:
        raise RuntimeError("Missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY/SUPABASE_KEY in environment.")
    return create_client(SUPABASE_URL, SUPABASE_KEY)


def upload_crop_image(
    sb: Client,
    image_bytes: bytes,
    filename: str,
    content_type: Optional[str],
) -> Optional[str]:
    ext = os.path.splitext(filename or "")[1].lower() or ".jpg"
    object_path = f"diagnostics/{datetime.now(timezone.utc).strftime('%Y/%m/%d')}/{uuid.uuid4().hex}{ext}"

    sb.storage.from_(SUPABASE_BUCKET).upload(
        path=object_path,
        file=image_bytes,
        file_options={"content-type": content_type or "image/jpeg", "upsert": "false"},
    )
    public_url = sb.storage.from_(SUPABASE_BUCKET).get_public_url(object_path)
    if isinstance(public_url, str):
        return public_url
    if isinstance(public_url, dict):
        return public_url.get("publicUrl") or public_url.get("public_url")
    return getattr(public_url, "public_url", None)


def run_ai_diagnosis(
    site_name: str,
    region_location: str,
    date_planted: str,
    soil_type: str,
    seedling_crop_type: str,
    weekly_observation: str,
    image_bytes: Optional[bytes] = None,
    image_mime: Optional[str] = None,
) -> tuple[str, str]:
    """
    Connect your existing AI model / fallback chain here.
    Returns (diagnostic_report, ai_engine).
    """
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return (
            f"### Diagnostic Summary (Fallback)\n"
            f"- **Site:** {site_name} ({region_location})\n"
            f"- **Crop:** {seedling_crop_type} | **Soil:** {soil_type} | **Planted:** {date_planted}\n"
            f"- **Observation:** {weekly_observation}\n\n"
            f"Configure `GEMINI_API_KEY` (or your preferred AI model) on Render for full model analysis.",
            "fallback-no-api-key",
        )

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    prompt = (
        f"You are an agricultural agronomist diagnosing field issues.\n"
        f"Site / Farm Name: {site_name}\n"
        f"Region / Location: {region_location}\n"
        f"Crop Type: {seedling_crop_type}\n"
        f"Soil Type: {soil_type}\n"
        f"Date Planted: {date_planted}\n"
        f"Field Observation: {weekly_observation}\n\n"
        f"Provide: 1) Likely causes (pests, disease, nutrient/water stress), "
        f"2) Immediate field actions, and 3) Prevention steps."
    )

    contents: list = [prompt]
    if image_bytes:
        contents.append(
            types.Part.from_bytes(
                data=image_bytes,
                mime_type=image_mime or "image/jpeg",
            )
        )

    # Swap or chain models here according to your preferred model/fallback setup
    model_name = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
    response = client.models.generate_content(
        model=model_name,
        contents=contents,
    )
    report_text = (response.text or "").strip() or "No diagnostic text returned by model."
    return report_text, model_name


@app.get("/")
def health_check():
    return {"status": "ok", "service": "crop-diagnostics-api"}


@app.post("/api/diagnose")
async def diagnose_crop(
    site_name: str = Form(...),
    region_location: str = Form(...),
    date_planted: str = Form("Not specified"),
    soil_type: str = Form("Not specified"),
    seedling_crop_type: str = Form(...),
    weekly_observation: str = Form(...),
    farmer_email: str = Form(""),
    image: Optional[UploadFile] = File(None),
):
    try:
        sb = get_supabase()

        image_bytes: Optional[bytes] = None
        image_url: Optional[str] = None
        if image is not None and image.filename:
            image_bytes = await image.read()
            if image_bytes:
                image_url = upload_crop_image(
                    sb=sb,
                    image_bytes=image_bytes,
                    filename=image.filename,
                    content_type=image.content_type,
                )

        diagnostic_report, ai_engine = run_ai_diagnosis(
            site_name=site_name,
            region_location=region_location,
            date_planted=date_planted,
            soil_type=soil_type,
            seedling_crop_type=seedling_crop_type,
            weekly_observation=weekly_observation,
            image_bytes=image_bytes,
            image_mime=image.content_type if image else None,
        )

        # Match these column names to your actual `farm_reports` table columns in Supabase
        row_payload = {
            "site_name": site_name.strip(),
            "region_location": region_location.strip(),
            "date_planted": date_planted.strip(),
            "soil_type": soil_type.strip(),
            "crop_type": seedling_crop_type.strip(),
            "observation": weekly_observation.strip(),
            "farmer_email": farmer_email.strip() or None,
            "image_url": image_url,
            "ai_engine": ai_engine,
            "diagnostic_report": diagnostic_report,
            "status": "diagnosed",
        }

        insert_res = sb.table(REPORTS_TABLE).insert(row_payload).execute()
        saved_row = insert_res.data[0] if insert_res.data else row_payload

        return {
            "status": "ok",
            "id": saved_row.get("id"),
            "ai_engine": ai_engine,
            "image_url": image_url,
            "diagnostic_report": diagnostic_report,
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/api/reports")
def list_reports(site_name: Optional[str] = None, limit: int = 50):
    try:
        sb = get_supabase()
        query = sb.table(REPORTS_TABLE).select("*")
        if site_name and site_name.strip():
            query = query.ilike("site_name", f"%{site_name.strip()}%")
        res = query.order("created_at", desc=True).limit(limit).execute()
        return {"reports": res.data or []}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
