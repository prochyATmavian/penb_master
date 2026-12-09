FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
    PENB_DATA=/var/lib/penb REBUILD_ROOT=/srv/engine
WORKDIR /srv/engine
RUN apt-get update && apt-get install -y --no-install-recommends fonts-liberation2 libgomp1 libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -g 10260 penb && useradd --no-create-home --uid 10260 --gid penb penb \
    && install -d -o penb -g penb -m 0700 /var/lib/penb
COPY requirements.txt ./
# The external Radiance binaries in this release are packaged only for Linux x86-64.
RUN if [ "$(uname -m)" = aarch64 ]; then sed -i '/^pyradiance==/d' requirements.txt; fi \
    && python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt \
    && python -m pip check
COPY backend/ backend/
COPY scripts/ scripts/
COPY validation/penb/mpo-2022/ validation/penb/mpo-2022/
COPY web/vendor/ web/vendor/
WORKDIR /srv/engine/penb-master
COPY studio/ studio/
COPY frontend/ frontend/
USER penb
HEALTHCHECK --interval=30s --timeout=6s --start-period=45s --retries=3 \
    CMD python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8788/studio/projects', timeout=5).close()"
CMD ["python", "-m", "uvicorn", "studio.server:app", "--host", "0.0.0.0", "--port", "8788", "--no-access-log", "--no-proxy-headers"]
