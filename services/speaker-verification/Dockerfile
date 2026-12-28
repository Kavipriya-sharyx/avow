# Speaker verification (CPU only). Build from this folder:  docker build -t avow-speaker-verification .
FROM python:3.11-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_RETRIES=10 PIP_DEFAULT_TIMEOUT=100
WORKDIR /srv

# constraints.txt pins the indirect dependencies too.
COPY requirements.txt requirements-base.txt constraints.txt ./
RUN pip install --extra-index-url https://download.pytorch.org/whl/cpu -c constraints.txt \
      torch==2.5.1+cpu torchaudio==2.5.1+cpu \
 && pip install --extra-index-url https://download.pytorch.org/whl/cpu -c constraints.txt -r requirements.txt

# The models are part of the image; nothing is downloaded at run time.
COPY scripts/download_model.py /tmp/download_model.py
RUN HF_HOME=/tmp/hf python /tmp/download_model.py /opt/model /opt/asr /opt/antispoof \
 && rm -rf /tmp/hf /tmp/download_model.py /opt/model/.cache /opt/asr/.cache \
 && chmod -R a+rX /opt/model /opt/asr /opt/antispoof

COPY app app
RUN useradd --system --uid 10001 --no-create-home app
USER app
ENV MODEL_DIR=/opt/model ASR_MODEL_DIR=/opt/asr ANTISPOOF_MODEL_DIR=/opt/antispoof HF_HUB_OFFLINE=1 HF_HOME=/tmp/hf MPLCONFIGDIR=/tmp/matplotlib OMP_NUM_THREADS=2
# OMP_NUM_THREADS matches the CPU limit in docker-compose.yml: more threads than CPUs is much slower.
EXPOSE 8791
HEALTHCHECK --start-period=60s CMD python -c "import json,sys,urllib.request as u; sys.exit(0 if json.load(u.urlopen('http://127.0.0.1:8791/health', timeout=5))['model_loaded'] else 1)"
# No access log: the app logs route templates and call IDs itself.
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8791", "--no-access-log", "--no-server-header"]
