import os
import requests
import streamlit as st


def get_default_backend_url() -> str:
    try:
        if "API_BASE_URL" in st.secrets and st.secrets["API_BASE_URL"]:
            return str(st.secrets["API_BASE_URL"]).strip().rstrip("/")
    except Exception:
        pass
    return os.environ.get("API_BASE_URL", "http://localhost:8000").strip().rstrip("/")


API_BASE_URL = get_default_backend_url()

st.set_page_config(
    page_title="Crop Diagnostics App",
    page_icon="🌱",
    layout="centered",
)

st.title("🌱 Crop Diagnostics & Site Assistant")
st.caption("Submit field observations and crop photos for instant AI agricultural guidance.")

# Sidebar configuration
with st.sidebar:
    st.header("Connection Settings")
    backend_url = st.text_input("FastAPI Backend URL", value=API_BASE_URL).strip().rstrip("/")
    reports_path = st.text_input("Reports Endpoint Path", value="/api/reports").strip()
    if reports_path and not reports_path.startswith("/"):
        reports_path = f"/{reports_path}"

    if st.button("Check Backend (/docs)", use_container_width=True):
        try:
            health_res = requests.get(f"{backend_url}/docs", timeout=20)
            if health_res.status_code == 200:
                st.success("Backend is reachable!")
            else:
                st.warning(f"Backend responded with HTTP {health_res.status_code}")
        except requests.exceptions.RequestException as exc:
            st.error(f"Connection failed: {exc}")

    st.markdown("---")
    st.markdown(
        "**Tip:** On a phone, use **Take Photo** or **Browse Files** to attach a clear image of affected leaves, stems, or soil."
    )

tab1, tab2 = st.tabs(["📝 New Diagnosis", "📊 Past Reports"])

# ============================================================
# TAB 1: NEW DIAGNOSIS FORM
# ============================================================
with tab1:
    with st.form("crop_diagnostic_form", clear_on_submit=False):
        site_name = st.text_input("Site / Farm Name *", placeholder="e.g., Thohoyandou Plot B")
        region_location = st.text_input("Region / Location *", placeholder="e.g., Thohoyandou, Limpopo")

        col1, col2 = st.columns(2)
        with col1:
            seedling_crop_type = st.text_input("Seedling / Crop Type *", placeholder="e.g., Maize, Cabbage, Beetroot")
        with col2:
            soil_type = st.text_input("Soil Type", placeholder="e.g., Loamy, Clay, Sandy")

        col3, col4 = st.columns(2)
        with col3:
            date_planted = st.text_input("Date Planted", placeholder="e.g., 2026-10-15")
        with col4:
            farmer_email = st.text_input("Email for Report Copy (Optional)", placeholder="farmer@example.com")

        weekly_observation = st.text_area(
            "Field Observation / Issue Reported *",
            height=110,
            placeholder="Describe leaf yellowing, pests, wilting, irrigation issues, etc.",
        )

        uploaded_image = st.file_uploader(
            "Upload Crop / Site Photo (Optional)",
            type=["jpg", "jpeg", "png", "webp"],
        )

        submitted = st.form_submit_button("Run Diagnostic", type="primary", use_container_width=True)

    if submitted:
        if (
            not site_name.strip()
            or not region_location.strip()
            or not seedling_crop_type.strip()
            or not weekly_observation.strip()
        ):
            st.error("Please fill in all required fields marked with `*`.")
        elif not backend_url:
            st.error("Please set a valid FastAPI Backend URL in the sidebar or Streamlit Secrets.")
        else:
            form_data = {
                "site_name": site_name.strip(),
                "region_location": region_location.strip(),
                "date_planted": date_planted.strip() or "Not specified",
                "soil_type": soil_type.strip() or "Not specified",
                "seedling_crop_type": seedling_crop_type.strip(),
                "weekly_observation": weekly_observation.strip(),
                "farmer_email": farmer_email.strip(),
            }

            files = {}
            if uploaded_image is not None:
                files["image"] = (
                    uploaded_image.name,
                    uploaded_image.getvalue(),
                    uploaded_image.type or "image/jpeg",
                )

            with st.spinner("Analyzing site data and generating agricultural report..."):
                try:
                    response = requests.post(
                        f"{backend_url}/api/diagnose",
                        data=form_data,
                        files=files if files else None,
                        timeout=90,
                    )

                    if response.status_code == 200:
                        result = response.json()
                        st.success(f"Diagnosis complete — Engine: `{result.get('ai_engine', 'AI')}`")

                        if result.get("image_url"):
                            st.image(result["image_url"], caption="Uploaded Crop Image", use_container_width=True)

                        st.markdown("### Diagnostic Report")
                        st.markdown(result.get("diagnostic_report", "No report text returned."))
                    else:
                        st.error(f"Backend returned HTTP {response.status_code}: {response.text}")

                except requests.exceptions.RequestException as exc:
                    st.error(f"Could not reach backend at `{backend_url}`: {exc}")

# ============================================================
# TAB 2: PAST REPORTS VIEWER
# ============================================================
with tab2:
    st.subheader("Saved Farm Reports")
    site_filter = st.text_input("Filter by Site Name (optional)", placeholder="Leave blank for recent reports")

    if st.button("Load Reports", use_container_width=True):
        try:
            params = {"site_name": site_filter.strip()} if site_filter.strip() else {}
            res = requests.get(f"{backend_url}{reports_path}", params=params, timeout=30)

            if res.status_code == 200:
                reports = res.json().get("reports", [])
                if not reports:
                    st.info("No matching reports found.")
                for item in reports:
                    title = (
                        f"{item.get('site_name', 'Site')} — "
                        f"{item.get('crop_type', item.get('seedling_crop_type', 'Crop'))} "
                        f"({item.get('status', 'resolved')})"
                    )
                    with st.expander(title):
                        st.write(f"**Location:** {item.get('region_location', 'N/A')}")
                        st.write(f"**Soil:** {item.get('soil_type', 'N/A')} | **Planted:** {item.get('date_planted', 'N/A')}")
                        st.write(f"**Observation:** {item.get('observation', item.get('weekly_observation', 'N/A'))}")
                        st.write(f"**AI Engine:** {item.get('ai_engine', 'N/A')}")
                        st.markdown("---")
                        st.markdown(item.get("diagnostic_report", ""))
            elif res.status_code == 404:
                st.warning(f"`GET {reports_path}` returned 404 on the backend. Check the route path in your FastAPI `main.py`.")
            else:
                st.error(f"Failed to load reports (HTTP {res.status_code}): {res.text}")
        except requests.exceptions.RequestException as exc:
            st.error(f"Error connecting to backend: {exc}")
