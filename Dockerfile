FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends g++ make && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY cpp_kernel/ cpp_kernel/
RUN cd cpp_kernel && g++ -std=c++17 -O3 -pthread -shared -fPIC risk_kernel.cpp -o librisk_kernel.so

COPY backend/ backend/
COPY frontend/ frontend/
COPY tests/ tests/

EXPOSE 8000
CMD ["sh", "-c", "uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
