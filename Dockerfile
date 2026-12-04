# podgen -- works on Hugging Face Spaces (Docker SDK, port 7860),
# Render, Fly, or any container host.
FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

RUN useradd -m -u 1000 user
WORKDIR /home/user/app

COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=user . .

ENV PODGEN_DATA_DIR=/home/user/app/data PORT=7860
EXPOSE 7860
USER user
CMD ["uvicorn", "podgen.main:app", "--host", "0.0.0.0", "--port", "7860"]
