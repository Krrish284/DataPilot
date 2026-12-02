FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app app
COPY static static
COPY run.py .
RUN useradd -m pilot && mkdir /data && chown pilot /data
USER pilot
ENV HOST=0.0.0.0 DATAPILOT_DATA=/data
EXPOSE 8000
CMD ["python", "run.py"]
