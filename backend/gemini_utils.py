# backend/gemini_utils.py
import os
import json
import google.generativeai as genai
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Configure the Gemini API with your key
try:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY not found in .env file.")
    genai.configure(api_key=api_key)
except Exception as e:
    print(f"Error configuring Gemini API: {e}")
    # Don't raise here - let individual functions handle missing API key

def structure_text_with_ai(raw_resume_text: str) -> dict:
    """
    Uses the Gemini model to parse raw resume text into a structured JSON object.

    Args:
        raw_resume_text: A string containing the full text from the resume.

    Returns:
        A dictionary with the structured resume data.
    """
    raw_resume_text = (raw_resume_text or "").strip()
    if not raw_resume_text:
        return {}

    # Define the JSON schema the AI must follow - now with full shapes
    json_schema = """
    {
      "personal": {
        "name": "",
        "email": "",
        "phone": "",
        "location": "",
        "legalStatus": "",
        "linkedin": ""
      },
      "summary": "",
      "experience": [
        {
          "id": "exp1",
          "jobTitle": "",
          "company": "",
          "dates": "",
          "location": "",
          "description": ""
        }
      ],
      "education": [
        {
          "id": "edu1",
          "degree": "",
          "institution": "",
          "graduationYear": "",
          "gpa": "",
          "achievements": ""
        }
      ],
      "skills": [
        {
          "id": "skill1",
          "category": "",
          "skills_list": ""
        }
      ],
      "projects": [
        {
          "id": "proj1",
          "title": "",
          "date": "",
          "description": ""
        }
      ],
      "publications": [
        {
          "id": "pub1",
          "title": "",
          "authors": "",
          "journal": "",
          "date": "",
          "link": ""
        }
      ],
      "certifications": [
        {
          "id": "cert1",
          "name": "",
          "issuer": "",
          "date": ""
        }
      ]
    }
    """

    # Prompt for the AI model - explicit about filling projects/publications/certs
    prompt = f"""
You are an expert resume parsing assistant.

Analyze the following raw text extracted from a resume and convert it into a structured JSON object.
The JSON object must follow this exact schema:

{json_schema}

Rules:
- Return a SINGLE JSON object.
- Include ALL top-level keys from the schema:
  personal, summary, experience, education, skills, projects, publications, certifications.
- For list fields (experience, education, skills, projects, publications, certifications):
  • If you find entries in the resume, fill the array with one object per entry.
  • If that section is truly not present, return an empty array [] for that key.
- For string fields, use "" when the value is unknown.
- Do NOT add extra keys.
- Do NOT wrap the JSON in markdown or backticks. Output plain JSON only.

For the 'description' and 'achievements' fields, keep the original bullet/line-break structure where possible.

Raw resume text:
---
{raw_resume_text}
---
JSON:
""".strip()

    if not os.getenv("GEMINI_API_KEY"):
        raise ValueError("GEMINI_API_KEY not found in environment")

    try:
        model = genai.GenerativeModel("gemini-2.5-flash")
        response = model.generate_content(prompt)
        cleaned_json_string = response.text.strip()
        cleaned_json_string = cleaned_json_string.replace("```json", "").replace("```", "").strip()

        structured_data = json.loads(cleaned_json_string)

        # Ensure required top-level keys exist (including the new sections)
        required_keys = [
            "personal",
            "summary",
            "experience",
            "education",
            "skills",
            "projects",
            "publications",
            "certifications",
        ]
        missing = [k for k in required_keys if k not in structured_data]
        if missing:
            raise ValueError(f"AI response missing required keys: {', '.join(missing)}")

        return structured_data

    except Exception as e:
        print(f"An error occurred while calling the Gemini API or parsing its response: {e}")
        raise Exception("Failed to parse resume using AI. Check GEMINI_API_KEY and model availability.") from e

# --- NEW: Elevator Pitch Function for Gemini ---
def generate_elevator_pitch(resume_data: dict) -> str:
    """Generates a concise elevator pitch from resume data using Gemini."""

    # Extract relevant info from resume_data
    personal = resume_data.get('personal', {})
    summary = resume_data.get('summary', '')
    experience = resume_data.get('experience', [])
    skills = resume_data.get('skills', [])
    education = resume_data.get('education', [])
    projects = resume_data.get('projects', [])

    # Concatenate relevant information for the prompt
    context_parts = []
    if personal.get('name'):
        context_parts.append(f"Name: {personal['name']}")
    if personal.get('jobTitle'):
        context_parts.append(f"Current Role: {personal['jobTitle']}")
    if summary:
        # Strip HTML from summary for pitch generation, as pitch should be plain text
        from bs4 import BeautifulSoup
        clean_summary = BeautifulSoup(summary, 'html.parser').get_text(separator=' ')
        context_parts.append(f"Summary: {clean_summary}")

    if experience:
        exp_strings = []
        for exp in experience:
            # Strip HTML from description for pitch generation
            from bs4 import BeautifulSoup
            clean_description = BeautifulSoup(exp.get('description', ''), 'html.parser').get_text(separator=' ')
            exp_strings.append(f"- {exp.get('jobTitle', '')} at {exp.get('company', '')} ({exp.get('dates', '')}). Description: {clean_description}")
        context_parts.append("Experience:\n" + "\n".join(exp_strings))

    if skills:
        skill_strings = []
        for skill_cat in skills:
            if skill_cat.get('category') and skill_cat.get('skills_list'):
                # skills_list is now expected to be plain text, so no need to strip HTML
                skill_strings.append(f"- {skill_cat['category']}: {skill_cat['skills_list']}")
            elif skill_cat.get('skills_list'):
                # skills_list is now expected to be plain text
                skill_strings.append(f"- {skill_cat['skills_list']}")
        context_parts.append("Skills:\n" + "\n".join(skill_strings)) # Join by newline as requested for plain text skills

    if projects:
        proj_strings = []
        for proj in projects:
            # Strip HTML from description for pitch generation
            from bs4 import BeautifulSoup
            clean_description = BeautifulSoup(proj.get('description', ''), 'html.parser').get_text(separator=' ')
            proj_strings.append(f"- {proj.get('title', '')} ({proj.get('date', '')}). Description: {clean_description}")
        context_parts.append("Projects:\n" + "\n".join(proj_strings))

    if education:
        edu_strings = []
        for edu in education:
            # Strip HTML from achievements for pitch generation
            from bs4 import BeautifulSoup
            clean_achievements = BeautifulSoup(edu.get('achievements', ''), 'html.parser').get_text(separator=' ')
            edu_strings.append(f"- {edu.get('degree', '')} from {edu.get('institution', '')} ({edu.get('graduationYear', '')}). Achievements: {clean_achievements}")
        context_parts.append("Education:\n" + "\n".join(edu_strings))


    full_context = "\n\n".join(context_parts)

    prompt = f"""
    Based on the following resume data, generate a compelling and concise 30-second elevator pitch.
    The pitch should be professional, engaging, and highlight the candidate's key strengths, experiences, and career goals.
    Focus on what makes the candidate unique and valuable.
    Keep it under 100 words.

    Resume Details:
    ---
    {full_context}
    ---

    Elevator Pitch:
    """

    try:
        model = genai.GenerativeModel('gemini-2.0-flash')
        response = model.generate_content(prompt)
        return response.text.strip()
    except Exception as e:
        print(f"Error calling Gemini for elevator pitch: {e}")
        return "Could not generate elevator pitch at this time."

import re
import google.generativeai as genai

import re
import google.generativeai as genai

def enhance_section_with_ai(section_name, text_to_enhance):
    """
    Enhances a given text section using a generative AI model.

    Args:
        section_name (str): e.g., "Summary", "Experience Description", "skills", "pitch"
        text_to_enhance (str): original text

    Returns:
        list[str]: enhanced alternatives
    """
    src = (text_to_enhance or "").strip()
    if not src:
        return []

    try:
        model = genai.GenerativeModel("gemini-2.0-flash")
        name_lower = (section_name or "").strip().lower()

        # ---------------- PITCH: first-person, 5 alts ----------------
        if name_lower in {"pitch", "elevator pitch", "elevator_pitch"}:
            prompt = f"""
You are an expert career coach. Rewrite the elevator pitch below.

Requirements:
- Write strictly in FIRST PERSON (“I”, “my”). Do NOT use the candidate’s name or third-person pronouns.
- Professional, confident tone.
- One paragraph per version, about 80–120 words.
- No headings (e.g., “Version 1”), no bullets, no numbers, no markdown.
- Do not invent employers, titles, or achievements not implied by the source.
- Return ONLY the 5 versions separated by the delimiter <ALT>. No code fences, no language labels.

Original:
{src}
"""
            resp = model.generate_content(prompt)
            raw = (getattr(resp, "text", "") or "").strip()

            parts = [p.strip() for p in (raw.split("<ALT>") if "<ALT>" in raw
                     else re.split(r"\n{2,}|\r?\n-\s*", raw)) if p.strip()]

            cleaned, seen = [], set()
            for p in parts:
                p = re.sub(r"^`+|`+$", "", p).strip()
                p = re.sub(r"^\s*(\*\*?)?\s*version\s*\d+\s*[:\-\.]?\s*\**\s*", "", p, flags=re.I)
                p = re.sub(r"^\s*[-•]\s*", "", p)
                if p and p not in seen and len(p.split()) >= 60:
                    seen.add(p)
                    cleaned.append(p)
                if len(cleaned) >= 5:
                    break
            return cleaned

        # ---------------- NON-PITCH: 3 alts, no “html” fence lines ----------------
        if name_lower == "skills":
            prompt_instruction = """
Rewrite the following skills list to be more organized and impactful.
Maintain the categorization (e.g., "Programming Languages:"). Separate different categories
with a newline. Do NOT use any HTML tags. Do NOT use markdown or code fences.
Return EXACTLY 3 alternatives separated by the delimiter <ALT>.
"""
        else:
            prompt_instruction = f"""
Rewrite the following {section_name} to be more impactful, professional, and concise.
If the original has bullet points, you may return an unordered HTML list (<ul><li>…</li></ul>).
If it has paragraphs, you may return HTML paragraphs (<p>…</p>).
Important:
- Do NOT wrap the output in markdown code fences.
- Do NOT include language labels like "html".
- Do NOT prefix with "Version 1:" etc.
Return EXACTLY 3 alternatives separated by the delimiter <ALT>.
"""

        prompt = f"""{prompt_instruction}

Original {section_name}:
{src}
"""
        response = model.generate_content(prompt)
        text = (getattr(response, "text", "") or "").strip()
        text = text.replace("\r", "")

        # Strip any stray code-fence markers/language labels if they appear anyway
        text = re.sub(r"```[a-zA-Z]*\s*", "", text)   # remove ```html\n or ```\n
        text = text.replace("```", "")

        # Split into versions
        parts = [p.strip() for p in (text.split("<ALT>") if "<ALT>" in text
                 else re.split(r"\n{2,}", text)) if p.strip()]

        cleaned = []
        for p in parts:
            # drop isolated language tokens like 'html'
            if p.lower() == "html":
                continue
            p = re.sub(r"^`+|`+$", "", p).strip()
            p = re.sub(r"^\s*(\*\*?)?\s*version\s*\d+\s*[:\-\.]?\s*\**\s*", "", p, flags=re.I)
            cleaned.append(p)

        return cleaned or [src]

    except Exception as e:
        print(f"Error enhancing section with AI: {e}")
        return [src]

