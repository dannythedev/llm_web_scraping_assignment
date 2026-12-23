# Playwright's official image already holds Python, the browsers and what they need from Linux.
# Its version must match the playwright version in requirements.txt.
FROM mcr.microsoft.com/playwright/python:v1.66.1-noble

WORKDIR /service

# Installed before the code is copied, so a code change does not install everything again.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

EXPOSE 8000

# ChatGPT needs a visible browser and a container has no screen, so Xvfb provides a virtual one, number 99.
ENV DISPLAY=:99

# Starts the virtual screen in the background (&), then the service.
# 0.0.0.0 makes the service reachable from outside the container.
CMD ["sh", "-c", "Xvfb :99 -screen 0 1280x720x24 & exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000"]
