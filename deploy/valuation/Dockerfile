FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 ca-certificates && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir xgboost-cpu==3.5.0 numpy==2.5.5 duckdb==1.5.6 scipy==1.18.1 httpx==0.28.1 pydantic==2.14.0 sqlalchemy==2.0.59 psycopg2-binary==2.9.11 psutil==7.2.2
WORKDIR /app
COPY src/sheriff_avm/__init__.py src/sheriff_avm/bundle.py src/sheriff_avm/worker.py src/sheriff_avm/neighbors.py /app/sheriff_avm/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 HOME=/tmp
USER 10001:10001
ENTRYPOINT ["python","-m","sheriff_avm.worker"]
