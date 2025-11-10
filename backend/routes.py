# backend/routes.py
from flask import Blueprint, request, jsonify, send_file, current_app
import io
import time
import traceback
import os
import re
import google.generativeai as genai

# Absolute imports so `python app.py` on Render works from the backend folder root
from document_generator import generate_docx_from_data, generate_pdf_from_data
from file_parser import parse_resume_file
from gemini_utils import generate_elevator_pitch  # your Gemini helper

from azure_utils import upload_parsed_resume

# Create a Blueprint for API routes
api_bp = Blueprint("api", __name__)


def _strip_html(s: str) -> str:
    if not s:
        return ""
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _build_summary_context(parsed: dict) -> str:
    """Flatten parsed resume dict into concise text for Gemini."""
    parts = []

    # Experience
    exp_lines = []
    for e in (parsed.get("experience") or []):
        title = (e.get("jobTitle") or "").strip()
        company = (e.get("company") or "").strip()
        dates = (e.get("dates") or "").strip()
        desc = _strip_html(e.get("description") or "")
        head = " - ".join([p for p in [f"{title} at {company}".strip(" at "), dates] if p])
        line = (head + (": " if head and desc else "") + desc).strip()
        if line:
            exp_lines.append(line)
    if exp_lines:
        parts.append("Experience:\n" + "\n".join(exp_lines[:8]))

    # Skills
    skills = ", ".join(
        (c.get("skills_list") or "").strip()
        for c in (parsed.get("skills") or [])
        if (c.get("skills_list") or "").strip()
    )
    if skills:
        parts.append("Skills:\n" + skills)

    # Education
    edu_lines = []
    for ed in (parsed.get("education") or []):
        degree = (ed.get("degree") or "").strip()
        inst = (ed.get("institution") or "").strip()
        year = (ed.get("graduationYear") or "").strip()
        edu_lines.append(" ".join(v for v in [degree, "—", inst, year] if v))
    if edu_lines:
        parts.append("Education:\n" + "; ".join(edu_lines))

    return "\n\n".join(parts).strip()


def _generate_summary_with_gemini(context: str) -> str:
    """Return a single-paragraph HTML summary (<p>…</p>) or '' on failure.
       Logs detailed info so we can see why it failed."""
    if not context:
        current_app.logger.warning("[summary] Empty context passed to Gemini")
        return ""

    api_key = os.environ.get("GEMINI_API_KEY", "")
    if not api_key:
        current_app.logger.warning("[summary] GEMINI_API_KEY missing")
        return ""

    current_app.logger.info(
        f"[summary] Context length: {len(context)} chars. Calling Gemini..."
    )  # DEBUG: Log call start

    try:
        import google.generativeai as genai
        # Optional: unblock over-strict safety filters that can silently drop output
        try:
            from google.generativeai.types import HarmCategory, HarmBlockThreshold

            safety_settings = {
                HarmCategory.HARM_CATEGORY_HARASSMENT: HarmBlockThreshold.BLOCK_NONE,
                HarmCategory.HARM_CATEGORY_HATE_SPEECH: HarmBlockThreshold.BLOCK_NONE,
                HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT: HarmBlockThreshold.BLOCK_NONE,
                HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT: HarmBlockThreshold.BLOCK_NONE,
            }
        except Exception:
            safety_settings = None

        genai.configure(api_key=api_key)
        model = genai.GenerativeModel("gemini-1.5-flash")

        prompt = f"""
You are an expert resume writer.
Using ONLY the data below, write a concise, high-impact professional summary for a resume.

Requirements:
- 3–4 sentences, single paragraph, 70–100 words.
- Third-person tone (no "I", "my").
- Focus on role/impact, core skills, tools, domains, and strengths.
- No headings, bullets, or markdown.

Candidate data:
{context}
""".strip()

        kwargs = {"safety_settings": safety_settings} if safety_settings else {}
        resp = model.generate_content(prompt, **kwargs)

        txt = getattr(resp, "text", "") or ""
        if txt.strip():
            current_app.logger.info("[summary] Gemini returned text successfully.")  # DEBUG
            return f"<p>{txt.strip()}</p>"

        # Log why it was empty
        pf = getattr(resp, "prompt_feedback", None)
        cands = getattr(resp, "candidates", None)
        current_app.logger.warning(
            f"[summary] Empty Gemini response. prompt_feedback={pf}, candidates_len={len(cands or [])}"
        )
        return ""
    except Exception as e:
        current_app.logger.exception(f"[summary] Gemini call failed: {e}")
        return ""


# -----------------------------
# Resume Parsing Endpoint
# -----------------------------
@api_bp.route("/parse-resume", methods=["POST"])
def parse_resume_route():
    current_app.logger.info(
        f"[/parse-resume] Received request. GEMINI_API_KEY set? {bool(os.environ.get('GEMINI_API_KEY'))}"
    )  # DEBUG: Log start and API key status

    if "file" not in request.files:
        current_app.logger.warning(
            "[/parse-resume] Missing 'file' part in request."
        )  # DEBUG
        return jsonify({"error": "No file part in the request"}), 400

    file = request.files["file"]
    if file.filename == "":
        current_app.logger.warning(
            "[/parse-resume] No file selected."
        )  # DEBUG
        return jsonify({"error": "No file selected"}), 400

    # Log file details
    try:
        file.seek(0, os.SEEK_END)
        file_size = file.tell()
        file.seek(0)  # Reset stream position
        current_app.logger.info(
            f"[/parse-resume] File received: '{file.filename}', Size: {file_size} bytes, Mime: {file.mimetype}"
        )
    except Exception:
        current_app.logger.warning("[/parse-resume] Could not determine file size.")

    try:
        # Call the parser utility
        result = parse_resume_file(file)
        current_app.logger.info(
            f"[/parse-resume] Parser returned status: {type(result)} | keys: {list(result.keys()) if isinstance(result, dict) else 'N/A'}"
        )

        if isinstance(result, dict) and "error" in result:
            current_app.logger.error(
                f"[/parse-resume] Parser reported error: {result['error']}"
            )
            return jsonify(result), 500

        # ---------------------------
        # Generate summary if missing
        # ---------------------------
        try:
            if not isinstance(result, dict):
                current_app.logger.info(
                    "[parse-resume] result is not a dict — skipping summary generation"
                )
                return jsonify(result), 200

            parsed = result.get("parsedData") or {}
            if not isinstance(parsed, dict):
                current_app.logger.info(
                    "[parse-resume] result['parsedData'] not a dict — skipping summary generation"
                )
                return jsonify(result), 200

            raw_summary = (parsed.get("summary") or "").strip()
            # Also treat common “empty HTML” as empty
            empty_htmls = {"<p></p>", "<p> </p>", "<p><br></p>", "<p>&nbsp;</p>"}
            is_empty = (raw_summary == "") or (raw_summary.lower() in empty_htmls)

            current_app.logger.info(
                f"[parse-resume] summary present? {not is_empty}; length={len(raw_summary)}"
            )

            if is_empty:
                # Build context from parsed resume and call Gemini
                ctx = _build_summary_context(parsed)
                current_app.logger.info(
                    f"[parse-resume] built context chars={len(ctx)}; Context start: {ctx[:50]}..."
                )

                gen_summary = _generate_summary_with_gemini(ctx)
                if gen_summary:
                    parsed["summary"] = gen_summary
                    current_app.logger.info(
                        "[parse-resume] summary generated via Gemini ✅"
                    )
                else:
                    current_app.logger.warning(
                        "[parse-resume] Gemini returned empty summary or failed ⚠️"
                    )

                    # ---------------------------
                    # Fallback summary (never blank)
                    # ---------------------------
                    title = company = ""
                    if (parsed.get("experience") or []):
                        first = parsed["experience"][0] or {}
                        title = (first.get("jobTitle") or "").strip()
                        company = (first.get("company") or "").strip()

                    # Flatten skills
                    skills_flat = ", ".join(
                        (c.get("skills_list") or "").strip()
                        for c in (parsed.get("skills") or [])
                        if (c.get("skills_list") or "").strip()
                    )
                    # Keep it readable (trim extremely long skills lists)
                    if len(skills_flat) > 180:
                        skills_flat = skills_flat[:177].rstrip(",; ") + "…"

                    bits = []
                    if title or company:
                        role = " ".join([v for v in [title, "at", company] if v])
                        bits.append(role)
                    if skills_flat:
                        bits.append(f"skills in {skills_flat}")

                    if bits:
                        fallback = "Experienced professional " + " with ".join(bits) + "."
                        parsed["summary"] = f"<p>{fallback}</p>"
                        current_app.logger.info(
                            "[parse-resume] summary populated via fallback ✅"
                        )
                    else:
                        current_app.logger.info(
                            "[parse-resume] no data to build fallback summary"
                        )
                # write back parsed in either case
                result["parsedData"] = parsed

        except Exception as inner_e:
            current_app.logger.exception(
                f"[parse-resume] summary-generation block crashed: {inner_e}"
            )

        # Log final return data (omitting large content for brevity)
        final_data_keys = (result.get("parsedData") or {}).keys()
        current_app.logger.info(
            f"[/parse-resume] Success. Returning final data with keys: {final_data_keys}"
        )

        return jsonify(result), 200

    except Exception:
        current_app.logger.error(
            "Unexpected error in /api/parse-resume:\n%s", traceback.format_exc()
        )
        return jsonify({"error": "INTERNAL_PARSE_ERROR"}), 500


# -----------------------------
# Submit Parsed Resume Endpoint
# -----------------------------
@api_bp.route("/submit-resume", methods=["POST"])
def submit_resume_route():
    data = request.get_json(silent=True) or {}

    parsed_resume = data.get("parsedResume")
    original_file_name = data.get("originalFileName")

    if not parsed_resume:
        return jsonify({"error": "parsedResume is required"}), 400

    try:
        blob_name = upload_parsed_resume(parsed_resume, original_file_name)
        current_app.logger.info(
            f"[/submit-resume] Stored parsed resume in blob: {blob_name}"
        )
        return jsonify(
            {
                "message": "Resume stored successfully",
                "blobName": blob_name,
            }
        ), 200
    except Exception:
        current_app.logger.exception(
            "[/submit-resume] Failed to upload parsed resume"
        )
        return jsonify({"error": "FAILED_TO_STORE_RESUME"}), 500


# -----------------------------
# DOCX Generation Endpoint
# -----------------------------
@api_bp.route("/generate-docx", methods=["POST"])
def generate_docx_route():
    try:
        # Force JSON so we fail fast with clear error when body isn't JSON
        payload = request.get_json(force=True, silent=False) or {}

        # Log incoming payload keys and image presence
        payload_keys = payload.keys()
        profile_pic_present = bool(payload.get("profilePicBase64"))
        logo_present = bool(payload.get("pamtenLogoBase64"))
        current_app.logger.info(
            f"[/generate-docx] Received payload keys: {payload_keys}. "
            f"Profile Pic: {profile_pic_present}, Logo: {logo_present}"
        )

        # Our generator already returns a BytesIO ready for send_file
        buf = generate_docx_from_data(payload)

        # File name: prefer name from payload, fallback with timestamp
        personal = payload.get("personal", {}) if isinstance(payload, dict) else {}
        base = (personal.get("name") or "resume").strip() or "resume"
        safe_base = "_".join(base.split())
        filename = f"{safe_base}.docx"

        current_app.logger.info(
            f"[/generate-docx] DOCX generated successfully. Filename: {filename}"
        )

        return send_file(
            buf,
            as_attachment=True,
            download_name=filename,
            mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
    except Exception:
        current_app.logger.error(
            "DOCX generation failed:\n%s", traceback.format_exc()
        )
        return jsonify({"error": "DOCX_GENERATION_FAILED"}), 500


# -----------------------------
# PDF Generation Endpoint
# -----------------------------
@api_bp.route("/generate-pdf", methods=["POST"])
def generate_pdf_route():
    try:
        payload = request.get_json(force=True, silent=False) or {}

        # Log incoming payload keys and image presence
        payload_keys = payload.keys()
        profile_pic_present = bool(payload.get("profilePicBase64"))
        logo_present = bool(payload.get("pamtenLogoBase64"))
        current_app.logger.info(
            f"[/generate-pdf] Received payload keys: {payload_keys}. "
            f"Profile Pic: {profile_pic_present}, Logo: {logo_present}"
        )

        pdf_bytes = generate_pdf_from_data(payload)

        personal = payload.get("personal", {}) if isinstance(payload, dict) else {}
        base = (personal.get("name") or "resume").strip() or "resume"
        safe_base = "_".join(base.split())
        filename = f"{safe_base}.pdf"

        current_app.logger.info(
            f"[/generate-pdf] PDF generated successfully. Filename: {filename}"
        )

        return send_file(
            io.BytesIO(pdf_bytes),
            as_attachment=True,
            download_name=filename,
            mimetype="application/pdf",
        )
    except Exception:
        current_app.logger.error(
            "PDF generation failed:\n%s", traceback.format_exc()
        )
        return jsonify({"error": "PDF_GENERATION_FAILED"}), 500


# -----------------------------
# Elevator Pitch Endpoint
# -----------------------------
@api_bp.route("/generate-elevator-pitch", methods=["POST"])
def generate_elevator_pitch_route():
    current_app.logger.info(
        f"[/generate-elevator-pitch] Received request. GEMINI_API_KEY set? {bool(os.environ.get('GEMINI_API_KEY'))}"
    )  # DEBUG: Log start and API key status

    try:
        payload = request.get_json(force=True, silent=False) or {}

        # Accept { "resumeData": ... }, { "parsedData": ... } or the raw object
        resume_data = payload.get("resumeData") or payload.get("parsedData") or payload

        if not isinstance(resume_data, dict) or not resume_data:
            current_app.logger.warning(
                "[/generate-elevator-pitch] Missing or invalid resume data in payload."
            )
            return jsonify({"error": "Missing or invalid resume data"}), 400

        # Log the incoming data (omitting deeply nested array contents)
        data_keys = resume_data.keys()
        exp_count = len(resume_data.get("experience") or [])
        skill_count = len(resume_data.get("skills") or [])
        current_app.logger.info(
            f"[/generate-elevator-pitch] Payload keys: {data_keys}. "
            f"Exp count: {exp_count}, Skill count: {skill_count}"
        )

        pitch = generate_elevator_pitch(resume_data)
        pitch_text = pitch if isinstance(pitch, str) else ""

        current_app.logger.info(
            f"[/generate-elevator-pitch] Pitch result type: {type(pitch)}. Length: {len(pitch_text)}"
        )

        return jsonify({"elevatorPitch": pitch_text}), 200
    except Exception:
        current_app.logger.error(
            "Elevator pitch generation failed:\n%s", traceback.format_exc()
        )
        return jsonify({"error": "ELEVATOR_PITCH_FAILED"}), 500


# -----------------------------
# Enhance Section Endpoint
# -----------------------------
@api_bp.route("/enhance-section", methods=["POST"])
def enhance_section_route():
    current_app.logger.info(
        f"[/enhance-section] Received request. GEMINI_API_KEY set? {bool(os.environ.get('GEMINI_API_KEY'))}"
    )  # DEBUG: Log start and API key status

    from gemini_utils import enhance_section_with_ai  # local import to avoid cycles

    try:
        payload = request.get_json(force=True, silent=False) or {}
        section_name = payload.get("sectionName", "").strip()
        text_to_enhance = payload.get("textToEnhance", "")

        current_app.logger.info(
            f"[/enhance-section] Enhancing section: '{section_name}'. Text length: {len(text_to_enhance)} chars."
        )  # DEBUG

        if (
            not section_name
            or not isinstance(text_to_enhance, str)
            or not text_to_enhance.strip()
        ):
            current_app.logger.warning(
                f"[/enhance-section] Invalid input received. Section: {section_name}"
            )
            return jsonify({"error": "INVALID_INPUT"}), 400

        versions = enhance_section_with_ai(section_name, text_to_enhance)

        # Log result
        versions_count = len(versions) if isinstance(versions, list) else 0
        current_app.logger.info(
            f"[/enhance-section] AI returned {versions_count} versions. Versions type: {type(versions)}"
        )

        # Ensure the exact shape the frontend expects
        if not isinstance(versions, list) or not versions:
            current_app.logger.error(
                "[/enhance-section] Enhancer returned non-list or empty result."
            )
            return jsonify({"error": "ENHANCER_RETURNED_EMPTY"}), 502

        return jsonify({"enhancedVersions": versions}), 200

    except Exception:
        current_app.logger.exception("Error in /api/enhance-section")
        return jsonify({"error": "ENHANCE_FAILED"}), 500
