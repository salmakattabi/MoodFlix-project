# MoodFlix app (Streamlit) - http://localhost:8501
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Streamlit settings: MoodFlix colours, no "Deploy" button, no usage statistics
ENV STREAMLIT_SERVER_HEADLESS=true \
    STREAMLIT_SERVER_PORT=8501 \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false \
    STREAMLIT_CLIENT_TOOLBAR_MODE=minimal \
    STREAMLIT_THEME_PRIMARY_COLOR="#303824" \
    STREAMLIT_THEME_BACKGROUND_COLOR="#f6f3eb" \
    STREAMLIT_THEME_SECONDARY_BACKGROUND_COLOR="#fffdf7" \
    STREAMLIT_THEME_TEXT_COLOR="#25251f"
EXPOSE 8501
CMD ["streamlit", "run", "app.py"]
